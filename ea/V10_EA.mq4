//+------------------------------------------------------------------+
//| V10_EA.mq4 - PowerFlow V10 Unified Capture EA                    |
//| MT4 (MQL4) - Single EA for all timeframes                       |
//+------------------------------------------------------------------+
#property copyright "PowerFlow V10"
#property link      "https://github.com/powerflow"
#property version   "10.00"
#property strict

#import "Ws2_32.dll"
int    socket(int af, int type, int protocol);
int    connect(int s, int& name[], int namelen);
int    send(int s, uchar& buf[], int len, int flags);
int    closesocket(int s);
int    WSAStartup(ushort wVersionRequested, int& lpWSAData[]);
int    WSACleanup();
#import

//--- Enums ---------------------------------------------------------+
enum ENUM_MODE {
   MODE_FORMING = 0,  // Forming bar (shift=0)
   MODE_CLOSED  = 1,  // Closed bar (shift=1)
   MODE_TICK    = 2   // Tick velocity mode (M1 only)
};

//--- Input Parameters -----------------------------------------------+
input group "=== V10 Bridge Connection ==="
input int    BridgePort         = 31685;      // V10 Bridge TCP port
input string BridgeHost         = "127.0.0.1";  // Bridge IP (localhost)

input group "=== Timeframe & Mode ==="
input ENUM_TIMEFRAMES Timeframe   = PERIOD_CURRENT;  // Chart timeframe (auto if attached)
input ENUM_MODE       Mode        = MODE_CLOSED; // Forming/Closed/Tick

input group "=== SDI Indicator Settings ==="
input string IndName            = "SDI TCSWL 600+"; // Exact SDI indicator name
input string RefSymbol          = "";             // Empty = current chart symbol

input group "=== Buffer Indices (SDI TCSWL 600+ Order) ==="
input int    BufIdx_AUD = 0;
input int    BufIdx_GBP = 1;
input int    BufIdx_JPY = 2;
input int    BufIdx_USD = 3;
input int    BufIdx_CAD = 4;
input int    BufIdx_EUR = 5;
input int    BufIdx_CHF = 6;
input int    BufIdx_NZD = 7;

input group "=== Capture Options ==="
input bool   IncludeOHLC        = true;
input bool   IncludeSpread      = true;
input bool   IncludeBidAsk      = true;
input bool   IncludeTickVolume  = true;
input bool   EnableAntiDuplicate= true;
input bool   DebugPrint         = false;

input group "=== Timezone ==="
input bool   NormalizeTimeToUTC        = true;    // Convert timestamps to UTC
input int    FallbackBrokerUTCOffsetHours = 2;    // Fallback when market closed/weekend

input group "=== Tick Mode (M1 Only) ==="
input int    VelocityWindowMs   = 5000;   // Rolling window for velocity (ms)
input double MinForceDelta      = 0.05;   // Min force change to send tick
input bool   ReplayOnInit       = false;  // Replay history on init
input int    ReplayBars         = 600;    // History bars to replay

//--- Constants ------------------------------------------------------+
#define RING_SIZE 500
#define WS_VERSION 0x0202

//--- Global Variables -----------------------------------------------+
int      g_wsaData[100];
string   g_symbol;
int      g_tf;
string   g_tfName;
string   g_lastKey = "";
string   g_lastSig = "";
int      g_sequence = 0;
datetime g_lastFormingSent = 0;
datetime g_lastClosedBarSent = 0;

// Ring buffer for tick velocity (MODE_TICK)
long     g_ringTimeMs[RING_SIZE];
double   g_ringUsd[RING_SIZE], g_ringGbp[RING_SIZE], g_ringEur[RING_SIZE], g_ringJpy[RING_SIZE];
double   g_ringCad[RING_SIZE], g_ringChf[RING_SIZE], g_ringAud[RING_SIZE], g_ringNzd[RING_SIZE];
int      g_ringHead  = 0;
int      g_ringCount = 0;

//+------------------------------------------------------------------+
//| OnInit                                                           |
//+------------------------------------------------------------------+
int OnInit() {
   WSAStartup(0x0202, g_wsaData);
   g_symbol = (RefSymbol == "") ? Symbol() : RefSymbol;
   SymbolSelect(g_symbol, true);
   g_tf     = (Timeframe == PERIOD_CURRENT) ? Period() : (int)Timeframe;
   g_tfName = TFName(g_tf);
   g_lastClosedBarSent = 0;

   if(Mode == MODE_TICK && g_tf != PERIOD_M1) {
      Print("[V10 EA] WARNING: MODE_TICK requires M1 timeframe. Current: ", g_tfName);
   }
   if(Mode == MODE_FORMING && g_tf == PERIOD_M1) {
      Print("[V10 EA] INFO: MODE_FORMING on M1 sends forming bars every tick.");
   }

   Print("[V10 EA] Init | Symbol=", g_symbol, " TF=", g_tfName, 
         " Mode=", EnumToString(Mode), 
         " Port=", BridgeHost, ":", BridgePort);

   if(ReplayOnInit) ReplayHistory();

   if(Mode != MODE_TICK) {
      EventSetTimer(1);  // 1 second timer for MODE_FORMING/MODE_CLOSED
   }

   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason) {
   EventKillTimer();
   WSACleanup();
}

void OnTimer() {
   if(Mode != MODE_TICK) {
      RunShift(Mode == MODE_FORMING ? 0 : 1);
   }
}
//+------------------------------------------------------------------+
//| OnTick (MODE_TICK only)                                          |
//+------------------------------------------------------------------+
void OnTick() {
   if(Mode != MODE_TICK) return;
   
   double usd,gbp,eur,jpy,cad,chf,aud,nzd;
   if(!ReadSDI(g_symbol, PERIOD_M1, 0, usd,gbp,eur,jpy,cad,chf,aud,nzd)) return;
   
   long nowMs = GetTickCount64Safe();
   PushSample(nowMs, usd,gbp,eur,jpy,cad,chf,aud,nzd);
   PurgeOldSamples(nowMs);
   
   double vUsd,vGbp,vEur,vJpy,vCad,vChf,vAud,vNzd;
   ComputeVelocity(nowMs, usd,gbp,eur,jpy,cad,chf,aud,nzd,
                   vUsd,vGbp,vEur,vJpy,vCad,vChf,vAud,vNzd);
   
   string sig = MakeSig(usd,gbp,eur,jpy,cad,chf,aud,nzd);
   if(EnableAntiDuplicate && IsBelowMinDelta(sig)) return;
   
   // Raw server timestamps for MT4 calls
   datetime barTime   = iTime(g_symbol, PERIOD_M1, 0);
   datetime closeTime = barTime + PeriodSeconds(PERIOD_M1);
   datetime srvTime   = TimeCurrent();
   
   double op,hi,lo,cl; long vol; int spr; double spPr,bid,ask,mid;
   ReadOHLC(g_symbol, PERIOD_M1, 0, op,hi,lo,cl,vol,spr,spPr,bid,ask,mid);
   
   // UTC-normalized timestamps for MakeSnapshotId and MakeJSON
   int offsetSec = NormalizeTimeToUTC ? GetBrokerUTCOffsetSec() : 0;
   datetime barTimeUtc   = barTime   - offsetSec;
   datetime closeTimeUtc = closeTime - offsetSec;
   datetime srvTimeUtc   = srvTime   - offsetSec;
   datetime capTimeUtc   = srvTimeUtc;
   
   g_sequence++;
   string snapId = MakeSnapshotId(g_symbol, srvTimeUtc, g_sequence);
   
   string json = MakeJSON(snapId, g_symbol,
                          barTimeUtc, closeTimeUtc, srvTimeUtc, capTimeUtc,
                          0, false,
                          op,hi,lo,cl,vol,spr,spPr,bid,ask,mid,
                          usd,gbp,eur,jpy,cad,chf,aud,nzd,
                          vUsd,vGbp,vEur,vJpy,vCad,vChf,vAud,vNzd,
                          g_ringCount);
   
   if(SendToPython(json)) {
      Remember(sig);
      if(DebugPrint) Print("[V10 EA Tick] Sent | ", g_symbol, " ticks=", g_ringCount);
   }
}

//+------------------------------------------------------------------+
//| REPLAY HISTORY                                                   |
//+------------------------------------------------------------------+
void ReplayHistory() {
   int bars = MathMax(1, ReplayBars);
   int sent = 0;
   Print("[V10 EA REPLAY] Start | ", g_symbol, " ", g_tfName, " | bars=", bars);
   
   for(int sh = bars; sh >= 1; sh--) {
      if(!HasUsableBar(g_symbol, g_tf, sh)) continue;
      
      double usd,gbp,eur,jpy,cad,chf,aud,nzd;
      if(!ReadSDI(g_symbol, g_tf, sh, usd,gbp,eur,jpy,cad,chf,aud,nzd)) continue;
      
      // Raw server timestamps for MT4 calls (iTime, iBarShift, etc.)
      datetime barTime   = iTime(g_symbol, g_tf, sh);
      datetime closeTime = barTime + PeriodSeconds(g_tf);
      datetime srvTime   = TimeCurrent();
      
      double op,hi,lo,cl; long vol; int spr; double spPr,bid,ask,mid;
      ReadOHLC(g_symbol, g_tf, sh, op,hi,lo,cl,vol,spr,spPr,bid,ask,mid);
      
      bool isClosed = (sh >= 1);
      
      g_sequence++;
      
      // UTC-normalized timestamps for MakeSnapshotId and MakeJSON
      int offsetSec = NormalizeTimeToUTC ? GetBrokerUTCOffsetSec() : 0;
      datetime barTimeUtc   = barTime   - offsetSec;
      datetime closeTimeUtc = closeTime - offsetSec;
      datetime srvTimeUtc   = srvTime   - offsetSec;
      datetime capTimeUtc   = srvTimeUtc;
      
      string snapId = MakeSnapshotId(g_symbol, g_tfName, srvTimeUtc, g_sequence);
      
      // Forming/Closed overload (with OHLC, volume, spread, bid/ask/mid, 8 forces)
      string json = MakeJSON(snapId, g_symbol, g_tfName, barTimeUtc, closeTimeUtc, srvTimeUtc, capTimeUtc,
                             sh, isClosed,
                             op,hi,lo,cl,vol,spr,spPr,bid,ask,mid,
                             usd,gbp,eur,jpy,cad,chf,aud,nzd);
      
      if(SendToPython(json)) sent++;
      Sleep(5);
      if(sent > 0 && sent % 100 == 0) Print("[V10 EA REPLAY] ...", sent, "/", bars);
   }
   Print("[V10 EA REPLAY] Done | ", sent, " snapshots sent");
}

//+------------------------------------------------------------------+
//| CAPTURE ONE SHIFT                                                |
//+------------------------------------------------------------------+
void RunShift(int shift) {
   if(!HasUsableBar(g_symbol, g_tf, shift)) return;
   
   double usd,gbp,eur,jpy,cad,chf,aud,nzd;
   if(!ReadSDI(g_symbol, g_tf, shift, usd,gbp,eur,jpy,cad,chf,aud,nzd)) return;
   
   // Raw server timestamps for MT4 calls (iTime, iBarShift, new bar detection)
   datetime barTime   = iTime(g_symbol, g_tf, shift);
   datetime closeTime = barTime + PeriodSeconds(g_tf);
   datetime srvTime   = TimeCurrent(); datetime capTime = srvTime;
   
   // MODE_CLOSED: send only ONCE per closed bar (raw barTime is immutable)
   if(shift == 1) {
      if(barTime == g_lastClosedBarSent) return;
   }
   
   double op,hi,lo,cl; long vol; int spr; double spPr,bid,ask,mid;
   ReadOHLC(g_symbol, g_tf, shift, op,hi,lo,cl,vol,spr,spPr,bid,ask,mid);
   
   string key = g_symbol + "_" + g_tfName;
   string sig = MakeSig(g_tf, barTime, usd,gbp,eur,jpy,cad,chf,aud,nzd, op,hi,lo,cl,vol);
   bool isClosed = (shift >= 1);
   
   // Anti-duplicate: extend to shift==0 (forming) with 30s heartbeat
   if(EnableAntiDuplicate && IsDuplicate(key, sig)) {
      if(shift == 0 && (TimeLocal() - g_lastFormingSent) < 30) return;
   }
   
   g_sequence++;
   
   // UTC-normalized timestamps for MakeSnapshotId and MakeJSON
   int offsetSec = NormalizeTimeToUTC ? GetBrokerUTCOffsetSec() : 0;
   datetime barTimeUtc   = barTime   - offsetSec;
   datetime closeTimeUtc = closeTime - offsetSec;
   datetime srvTimeUtc   = srvTime   - offsetSec;
   datetime capTimeUtc   = capTime   - offsetSec;
   
   string snapId = MakeSnapshotId(g_symbol, g_tfName, srvTimeUtc, g_sequence);
   
   string json = MakeJSON(snapId, g_symbol, g_tfName, barTimeUtc, closeTimeUtc, srvTimeUtc, capTimeUtc,
                          shift, isClosed, op,hi,lo,cl,vol,spr,spPr,bid,ask,mid,
                          usd,gbp,eur,jpy,cad,chf,aud,nzd);
   
   if(SendToPython(json)) {
      if(shift == 0 || shift == 1) Remember(key, sig);
      if(shift == 0) g_lastFormingSent = TimeLocal();
      if(shift == 1) g_lastClosedBarSent = barTime;  // Update only on success
      if(DebugPrint) Print("[V10 EA] Sent | ", g_symbol, " ", g_tfName, " shift=", shift, " bar=", TimeToString(barTime, TIME_MINUTES));
   }
}
//+------------------------------------------------------------------+
//| READ SDI INDICATOR                                               |
//+------------------------------------------------------------------+
bool ReadSDI(string sym, int tf, int shift,
             double& usd, double& gbp, double& eur, double& jpy,
             double& cad, double& chf, double& aud, double& nzd) {
   aud = iCustom(sym, tf, IndName, BufIdx_AUD, shift);
   gbp = iCustom(sym, tf, IndName, BufIdx_GBP, shift);
   jpy = iCustom(sym, tf, IndName, BufIdx_JPY, shift);
   usd = iCustom(sym, tf, IndName, BufIdx_USD, shift);
   cad = iCustom(sym, tf, IndName, BufIdx_CAD, shift);
   eur = iCustom(sym, tf, IndName, BufIdx_EUR, shift);
   chf = iCustom(sym, tf, IndName, BufIdx_CHF, shift);
   nzd = iCustom(sym, tf, IndName, BufIdx_NZD, shift);

   if(AllInvalid(usd,gbp,eur,jpy,cad,chf,aud,nzd)) return false;
   return true;
}

//+------------------------------------------------------------------+
//| READ OHLC                                                        |
//+------------------------------------------------------------------+
void ReadOHLC(string sym, int tf, int shift,
              double& op, double& hi, double& lo, double& cl,
              long& vol, int& spr, double& spPr,
              double& bid, double& ask, double& mid) {
   op  = IncludeOHLC ? iOpen(sym, tf, shift)  : 0.0;
   hi  = IncludeOHLC ? iHigh(sym, tf, shift)  : 0.0;
   lo  = IncludeOHLC ? iLow(sym, tf, shift)   : 0.0;
   cl  = IncludeOHLC ? iClose(sym, tf, shift) : 0.0;
   vol = IncludeTickVolume ? iVolume(sym, tf, shift) : 0;
   spr  = IncludeSpread ? (int)MarketInfo(sym, MODE_SPREAD) : 0;
   spPr = spr * MarketInfo(sym, MODE_POINT);
   bid  = IncludeBidAsk ? MarketInfo(sym, MODE_BID) : 0.0;
   ask  = IncludeBidAsk ? MarketInfo(sym, MODE_ASK) : 0.0;
   mid  = (bid > 0 && ask > 0) ? (bid + ask) / 2.0 : 0.0;
}

//+------------------------------------------------------------------+
//| JSON CONSTRUCTION (Forming/Closed)                               |
//+------------------------------------------------------------------+
string MakeJSON(string snapId, string sym, string tfName,
                datetime barT, datetime closeT, datetime srvT, datetime capT,
                int shift, bool isClosed,
                double op, double hi, double lo, double cl,
                long vol, int spr, double spPr,
                double bid, double ask, double mid,
                double usd, double gbp, double eur, double jpy,
                double cad, double chf, double aud, double nzd) {
   return StringFormat(
      "{"
      "\"schema_version\":\"1.0\","
      "\"snapshot_id\":\"%s\","
      "\"timestamp\":\"%s\","
      "\"source\":\"MT4_SDI\","
      "\"symbol\":\"%s\","
      "\"timeframe\":\"%s\","
      "\"bar_time\":%d,\"bar_close_time\":%d,"
      "\"server_time\":%d,\"capture_time\":%d,"
      "\"shift\":%d,\"is_closed_bar\":%s,"
      "\"open\":%.5f,\"high\":%.5f,\"low\":%.5f,\"close\":%.5f,"
      "\"tick_volume\":%d,"
      "\"spread_points\":%d,\"spread_price\":%.5f,"
      "\"bid\":%.5f,\"ask\":%.5f,\"mid\":%.5f,"
      "\"force_usd\":%.4f,\"force_gbp\":%.4f,\"force_eur\":%.4f,\"force_jpy\":%.4f,"
      "\"force_cad\":%.4f,\"force_chf\":%.4f,\"force_aud\":%.4f,\"force_nzd\":%.4f,"
      "\"bridge_version\":\"V10_EA_v10.0.0\""
      "}",
      snapId, ToISO8601UTC(capT),
      sym, tfName,
      (int)barT, (int)closeT,
      (int)srvT, (int)capT,
      shift, (isClosed ? "true" : "false"),
      op, hi, lo, cl, (int)vol,
      spr, spPr, bid, ask, mid,
      usd, gbp, eur, jpy, cad, chf, aud, nzd);
}

// Overload for MODE_TICK (includes velocity)
string MakeJSON(string snapId, string sym,
                datetime barT, datetime closeT, datetime srvT, datetime capT,
                int shift, bool isClosed,
                double op, double hi, double lo, double cl,
                long vol, int spr, double spPr,
                double bid, double ask, double mid,
                double usd, double gbp, double eur, double jpy,
                double cad, double chf, double aud, double nzd,
                double vUsd, double vGbp, double vEur, double vJpy,
                double vCad, double vChf, double vAud, double vNzd,
                int nbTicksFenetre) {
   return StringFormat(
      "{"
      "\"schema_version\":\"1.0\","
      "\"snapshot_id\":\"%s\","
      "\"timestamp\":\"%s\","
      "\"source\":\"MT4_SDI\","
      "\"symbol\":\"%s\","
      "\"timeframe\":\"M1\","
      "\"mode\":\"tick_velocity\","
      "\"bar_time\":%d,\"bar_close_time\":%d,"
      "\"server_time\":%d,\"capture_time\":%d,"
      "\"shift\":%d,\"is_closed_bar\":%s,"
      "\"open\":%.5f,\"high\":%.5f,\"low\":%.5f,\"close\":%.5f,"
      "\"tick_volume\":%d,"
      "\"spread_points\":%d,\"spread_price\":%.5f,"
      "\"bid\":%.5f,\"ask\":%.5f,\"mid\":%.5f,"
      "\"force_usd\":%.4f,\"force_gbp\":%.4f,\"force_eur\":%.4f,\"force_jpy\":%.4f,"
      "\"force_cad\":%.4f,\"force_chf\":%.4f,\"force_aud\":%.4f,\"force_nzd\":%.4f,"
      "\"vitesse_tick_usd\":%.4f,\"vitesse_tick_gbp\":%.4f,\"vitesse_tick_eur\":%.4f,\"vitesse_tick_jpy\":%.4f,"
      "\"vitesse_tick_cad\":%.4f,\"vitesse_tick_chf\":%.4f,\"vitesse_tick_aud\":%.4f,\"vitesse_tick_nzd\":%.4f,"
      "\"nb_ticks_fenetre\":%d,\"fenetre_ms\":%d,"
      "\"dernier_tick_timestamp\":\"%s\","
      "\"bridge_version\":\"V10_EA_v10.0.0\""
      "}",
      snapId, ToISO8601UTC(capT),
      sym,
      (int)barT, (int)closeT,
      (int)srvT, (int)capT,
      shift, (isClosed ? "true" : "false"),
      op, hi, lo, cl, (int)vol,
      spr, spPr, bid, ask, mid,
      usd, gbp, eur, jpy, cad, chf, aud, nzd,
      vUsd, vGbp, vEur, vJpy, vCad, vChf, vAud, vNzd,
      nbTicksFenetre, VelocityWindowMs,
      ToISO8601UTC(capT));
}

//+------------------------------------------------------------------+
//| TCP SEND                                                         |
//+------------------------------------------------------------------+
int MakeSockAddr0(int port) {
   int hi = (port >> 8) & 0xFF;
   int lo = port & 0xFF;
   return 2 + (hi << 16) + (lo << 24);
}

bool SendToPython(string message) {
   int sock = socket(2, 1, 6); // AF_INET, SOCK_STREAM, IPPROTO_TCP
   if(sock == -1) { if(DebugPrint) Print("[V10 EA] socket() failed"); return false; }
   
   int addr[4];
   addr[0] = MakeSockAddr0(BridgePort);
   addr[1] = 0x0100007F; // 127.0.0.1
   addr[2] = 0; addr[3] = 0;
   
   if(connect(sock, addr, 16) != 0) {
      if(DebugPrint) Print("[V10 EA] connect() failed to ", BridgeHost, ":", BridgePort);
      closesocket(sock); return false;
   }
   
   uchar buf[];
   StringToCharArray(message, buf, 0, WHOLE_ARRAY, CP_UTF8);
   int bytes = send(sock, buf, ArraySize(buf)-1, 0);
   closesocket(sock);
   
   if(bytes <= 0) { if(DebugPrint) Print("[V10 EA] send failed"); return false; }
   return true;
}

//+------------------------------------------------------------------+
//| UTILITIES                                                        |
//+------------------------------------------------------------------+

bool HasUsableBar(string sym, int tf, int shift) {
   return (iTime(sym, tf, shift) > 0 && iClose(sym, tf, shift) > 0);
}

bool AllInvalid(double a,double b,double c,double d,
                double e,double f,double g,double h) {
   if(IsOK(a)||IsOK(b)||IsOK(c)||IsOK(d)||
      IsOK(e)||IsOK(f)||IsOK(g)||IsOK(h)) return false;
   return true;
}

bool IsOK(double v) {
   if(v == EMPTY_VALUE) return false;
   if(v != v) return false; // NaN
   if(MathAbs(v) > 1000000.0) return false;
   return true;
}

string MakeSig(int tf, datetime bt,
               double a,double b,double c,double d,
               double e,double f,double gg,double h,
               double op,double hi,double lo,double cl,long vol) {
   return StringFormat("%d|%d|%.2f|%.2f|%.2f|%.2f|%.2f|%.2f|%.2f|%.2f|%.5f|%.5f|%.5f|%.5f|%d",
                       tf,(int)bt,a,b,c,d,e,f,gg,h,op,hi,lo,cl,(int)vol);
}

string MakeSig(double a,double b,double c,double d,
               double e,double f,double gg,double h) {
   return StringFormat("%.2f|%.2f|%.2f|%.2f|%.2f|%.2f|%.2f|%.2f", a,b,c,d,e,f,gg,h);
}

bool IsDuplicate(string key, string sig) {
   return (g_lastKey == key && g_lastSig == sig);
}

void Remember(string key, string sig) {
   g_lastKey = key; g_lastSig = sig;
}

string MakeSnapshotId(string sym, string tfName, datetime t, int seq) {
   return StringFormat("v10-%s-%s-%d-%06d", sym, tfName, (int)t, seq);
}

string MakeSnapshotId(string sym, datetime t, int seq) {
   return StringFormat("v10-%s-M1-%d-%06d", sym, (int)t, seq);
}

//+------------------------------------------------------------------+
//| BROKER UTC OFFSET (dynamic, DST-aware, weekend-safe)             |
//+------------------------------------------------------------------+
int GetBrokerUTCOffsetSec() {
   // rawDiff = TimeCurrent() - TimeGMT() in seconds
   long rawDiff = (long)TimeCurrent() - (long)TimeGMT();
   
   static int s_cachedOffsetSec = 0;
   static bool s_hasCachedOffset = false;
   
   // Market open: rawDiff between -12h (-43200) and +14h (+50400)
   if(rawDiff >= -43200 && rawDiff <= 50400) {
      // Round to nearest half-hour (1800s)
      s_cachedOffsetSec = (int)(MathRound((double)rawDiff / 1800.0) * 1800.0);
      s_hasCachedOffset = true;
      return s_cachedOffsetSec;
   }
   
   // Market closed / weekend: use cached or fallback
   return s_hasCachedOffset ? s_cachedOffsetSec : (FallbackBrokerUTCOffsetHours * 3600);
}

string ToISO8601UTC(datetime t) {
   // t MUST already be UTC (caller guarantees). No offset subtraction here.
   return StringFormat("%04d-%02d-%02dT%02d:%02d:%02d.000Z",
                       TimeYear(t), TimeMonth(t), TimeDay(t),
                       TimeHour(t), TimeMinute(t), TimeSeconds(t));
}

string TFName(int tf) {
   switch(tf) {
      case PERIOD_M1:  return "M1";
      case PERIOD_M5:  return "M5";
      case PERIOD_M15: return "M15";
      case PERIOD_M30: return "M30";
      case PERIOD_H1:  return "H1";
      case PERIOD_H4:  return "H4";
      case PERIOD_D1:  return "D1";
      case PERIOD_W1:  return "W1";
   }
   return IntegerToString(tf);
}

//+------------------------------------------------------------------+
//| TICK VELOCITY (MODE_TICK)                                        |
//+------------------------------------------------------------------+
void PushSample(long tMs, double usd,double gbp,double eur,double jpy,
                double cad,double chf,double aud,double nzd) {
   int idx;
   if(g_ringCount < RING_SIZE) {
      idx = (g_ringHead + g_ringCount) % RING_SIZE;
      g_ringCount++;
   } else {
      idx = g_ringHead;
      g_ringHead = (g_ringHead + 1) % RING_SIZE;
   }
   g_ringTimeMs[idx] = tMs;
   g_ringUsd[idx]=usd; g_ringGbp[idx]=gbp; g_ringEur[idx]=eur; g_ringJpy[idx]=jpy;
   g_ringCad[idx]=cad; g_ringChf[idx]=chf; g_ringAud[idx]=aud; g_ringNzd[idx]=nzd;
}

void PurgeOldSamples(long nowMs) {
   while(g_ringCount > 1 && (nowMs - g_ringTimeMs[g_ringHead]) > VelocityWindowMs) {
      g_ringHead = (g_ringHead + 1) % RING_SIZE;
      g_ringCount--;
   }
}

void ComputeVelocity(long nowMs,
                     double usd,double gbp,double eur,double jpy,
                     double cad,double chf,double aud,double nzd,
                     double& vUsd,double& vGbp,double& vEur,double& vJpy,
                     double& vCad,double& vChf,double& vAud,double& vNzd) {
   double dtSec = (nowMs - g_ringTimeMs[g_ringHead]) / 1000.0;
   if(g_ringCount < 2 || dtSec <= 0.0) {
      vUsd=vGbp=vEur=vJpy=vCad=vChf=vAud=vNzd=0.0;
      return;
   }
   int h = g_ringHead;
   vUsd = (usd - g_ringUsd[h]) / dtSec;
   vGbp = (gbp - g_ringGbp[h]) / dtSec;
   vEur = (eur - g_ringEur[h]) / dtSec;
   vJpy = (jpy - g_ringJpy[h]) / dtSec;
   vCad = (cad - g_ringCad[h]) / dtSec;
   vChf = (chf - g_ringChf[h]) / dtSec;
   vAud = (aud - g_ringAud[h]) / dtSec;
   vNzd = (nzd - g_ringNzd[h]) / dtSec;
}


bool IsBelowMinDelta(string sig) {
   if(g_lastSig == "") return false;
   double prev[8], cur[8];
   if(!ParseSig(g_lastSig, prev) || !ParseSig(sig, cur)) return false;
   for(int i = 0; i < 8; i++)
      if(MathAbs(cur[i] - prev[i]) >= MinForceDelta) return false;
   return true;
}

bool ParseSig(string sig, double& out[]) {
   string parts[];
   int n = StringSplit(sig, '|', parts);
   if(n != 8) return false;
   for(int i = 0; i < 8; i++) out[i] = StringToDouble(parts[i]);
   return true;
}

void Remember(string sig) { g_lastSig = sig; }

long GetTickCount64Safe() {
   static uint s_lastTick = 0;
   static long s_wrapOffset = 0;
   uint now = GetTickCount();
   if(now < s_lastTick) s_wrapOffset += 4294967296;
   s_lastTick = now;
   return s_wrapOffset + (long)now;
}

//+------------------------------------------------------------------+
