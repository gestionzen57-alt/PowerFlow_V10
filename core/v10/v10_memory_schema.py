#!/usr/bin/env python3
"""
v10_memory_schema.py — Schéma Mémoire Permanente pour Agent Autonome V10.

Architecture 3 couches (inspirée neurosciences cognitives) :
  1. EPISODIC  — "Qu'est-ce qui s'est passé ?" (traces temporelles, trades, décisions, événements)
  2. SEMANTIC  — "Qu'ai-je appris ?" (concepts, patterns, règles validées, connaissances)
  3. PROCEDURAL — "Comment faire ?" (skills, routines, algorithmes, hyper-paramètres)

Doctrine : R1 (agit), R4 (apprend), R7 (mesure), R9 (auditable), R10 (capital).
Stockage : SQLite (ACID, queryable, portable) + JSON export pour audit R9.
"""

from __future__ import annotations

import sqlite3
import json
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Any, Tuple
from dataclasses import dataclass, field, asdict
from enum import Enum
from contextlib import contextmanager

log = logging.getLogger(__name__)

# ─── Configuration ─────────────────────────────────────────────────────────

MEMORY_DB_PATH = "D:/Projet/V10/data/v10_memory.db"

# Rétention
EPISODIC_RETENTION_DAYS = 365      # 1 an pour trades/décisions
SEMANTIC_RETENTION_DAYS = 1095     # 3 ans pour connaissances
PROCEDURAL_RETENTION_DAYS = 1095   # 3 ans pour skills

# Index
EPISODIC_BATCH_SIZE = 100          # Insert batch
SEMANTIC_EMBEDDING_DIM = 384       # Pour future vector search (optionnel)

# ─── Enums & Types ─────────────────────────────────────────────────────────

class MemoryType(Enum):
    EPISODIC = "episodic"
    SEMANTIC = "semantic"
    PROCEDURAL = "procedural"


class EpisodeType(Enum):
    TRADE_OPEN = "trade_open"
    TRADE_CLOSE = "trade_close"
    SIGNAL_GENERATED = "signal_generated"
    SIGNAL_FILTERED = "signal_filtered"
    DECISION_MADE = "decision_made"
    CALIBRATION_RUN = "calibration_run"
    THRESHOLD_UPDATED = "threshold_updated"
    ERROR_OCCURRED = "error_occurred"
    MARKET_REGIME_CHANGE = "market_regime_change"
    FATBOY_GATE = "fatboy_gate"
    COALITION_DETECTED = "coalition_detected"
    SDI_ANOMALY = "sdi_anomaly"
    HEALTH_CHECK = "health_check"
    CAPITAL_SCALING = "capital_scaling"
    KILL_SWITCH = "kill_switch"


class SemanticCategory(Enum):
    PATTERN = "pattern"                    # Pattern de marché validé
    RULE = "rule"                          # Rôle de trading appris
    THRESHOLD = "threshold"                # Seuil calibré
    MARKET_REGIME = "market_regime"        # Caractéristiques régime
    PAIR_BEHAVIOR = "pair_behavior"        # Comportement spécifique paire
    INDICATOR_RELIABILITY = "indicator_reliability"  # Fiabilité indicateur
    RISK_PARAMETER = "risk_parameter"      # Paramètre risque validé
    CORRELATION = "correlation"            # Corrélation stable
    SEASONALITY = "seasonality"            # Pattern saisonnier


class ProceduralSkill(Enum):
    FATMAN_COMPUTE = "fatman_compute"
    SIGNAL_GENERATION = "signal_generation"
    CONTEXT_ANALYSIS = "context_analysis"
    RISK_SIZING = "risk_sizing"
    CALIBRATION = "calibration"
    THRESHOLD_OPTIMIZATION = "threshold_optimization"
    COALITION_DETECTION = "coalition_detection"
    REGIME_DETECTION = "regime_detection"
    SDI_VALIDATION = "sdi_validation"
    HEALTH_MONITORING = "health_monitoring"
    TRADE_EXECUTION = "trade_execution"
    CAPITAL_MANAGEMENT = "capital_management"


# ─── Dataclasses ───────────────────────────────────────────────────────────

@dataclass
class EpisodicMemory:
    """Trace épisodique — événement unique horodaté."""
    id: Optional[int] = None
    timestamp: str = ""                    # ISO 8601 UTC
    episode_type: str = ""
    payload: Dict = field(default_factory=dict)  # Données complètes de l'événement
    outcome: Optional[str] = None          # Résultat si applicable (win/loss/pending)
    pnl_pips: Optional[float] = None
    confidence: float = 0.0                # Confiance de l'agent (0-1)
    tags: List[str] = field(default_factory=list)  # Tags pour recherche
    context_hash: str = ""                 # Hash du contexte marché (pour groupement)
    audit_ref: str = ""                    # Référence audit trail (R9)


@dataclass
class SemanticMemory:
    """Connaissance sémantique — concept validé."""
    id: Optional[int] = None
    category: str = ""
    key: str = ""                          # Clé unique (ex: "pattern:EURUSD_M15_bull_flag")
    value: Dict = field(default_factory=dict)   # Contenu structuré
    confidence: float = 0.0                # Force de la croyance (0-1)
    evidence_count: int = 0                # Nb observations supportant
    contradict_count: int = 0              # Nb observations contredisant
    created_at: str = ""
    updated_at: str = ""
    last_validated: str = ""
    source_episodes: List[int] = field(default_factory=list)  # IDs épisodes sources
    tags: List[str] = field(default_factory=list)
    version: int = 1


@dataclass
class ProceduralMemory:
    """Skill procédural — routine exécutable."""
    id: Optional[int] = None
    skill_name: str = ""
    skill_type: str = ""
    params: Dict = field(default_factory=dict)      # Hyper-paramètres
    code_ref: str = ""                    # Référence fonction/module
    performance: Dict = field(default_factory=dict) # Métriques perf (sharpe, wr, etc.)
    success_count: int = 0
    failure_count: int = 0
    last_used: str = ""
    created_at: str = ""
    updated_at: str = ""
    version: int = 1
    is_active: bool = True
    dependencies: List[str] = field(default_factory=list)  # Autres skills requis


# ─── Memory Store ──────────────────────────────────────────────────────────

class MemoryStore:
    """
    Stockage mémoire unifié (SQLite + index).
    Thread-safe, ACID, queryable.
    """
    
    def __init__(self, db_path: str = MEMORY_DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_db()
        log.info(f"MemoryStore initialized: {self.db_path}")
    
    def _init_db(self):
        """Crée les tables si absent."""
        with self._get_conn() as conn:
            # EPISODIC
            conn.execute("""
                CREATE TABLE IF NOT EXISTS episodic (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    episode_type TEXT NOT NULL,
                    payload TEXT NOT NULL,           -- JSON
                    outcome TEXT,
                    pnl_pips REAL,
                    confidence REAL DEFAULT 0,
                    tags TEXT,                       -- JSON array
                    context_hash TEXT,
                    audit_ref TEXT,
                    created_at TEXT DEFAULT (datetime('now'))
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_episodic_timestamp ON episodic(timestamp)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_episodic_type ON episodic(episode_type)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_episodic_context ON episodic(context_hash)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_episodic_outcome ON episodic(outcome)")
            
            # SEMANTIC
            conn.execute("""
                CREATE TABLE IF NOT EXISTS semantic (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL,
                    key TEXT NOT NULL UNIQUE,
                    value TEXT NOT NULL,             -- JSON
                    confidence REAL DEFAULT 0,
                    evidence_count INTEGER DEFAULT 0,
                    contradict_count INTEGER DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_validated TEXT,
                    source_episodes TEXT,            -- JSON array
                    tags TEXT,                       -- JSON array
                    version INTEGER DEFAULT 1
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_semantic_category ON semantic(category)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_semantic_key ON semantic(key)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_semantic_confidence ON semantic(confidence)")
            
            # PROCEDURAL
            conn.execute("""
                CREATE TABLE IF NOT EXISTS procedural (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    skill_name TEXT NOT NULL UNIQUE,
                    skill_type TEXT NOT NULL,
                    params TEXT NOT NULL,            -- JSON
                    code_ref TEXT,
                    performance TEXT,                -- JSON
                    success_count INTEGER DEFAULT 0,
                    failure_count INTEGER DEFAULT 0,
                    last_used TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    version INTEGER DEFAULT 1,
                    is_active INTEGER DEFAULT 1,
                    dependencies TEXT                -- JSON array
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_procedural_type ON procedural(skill_type)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_procedural_active ON procedural(is_active)")
            
            # META - stats globales
            conn.execute("""
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT DEFAULT (datetime('now'))
                )
            """)
            
            conn.commit()
    
    @contextmanager
    def _get_conn(self):
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    
    # ═══════════════════════════════════════════════════════════════════════
    # EPISODIC
    # ═══════════════════════════════════════════════════════════════════════
    
    def write_episode(
        self,
        episode_type: str,
        payload: Dict,
        outcome: Optional[str] = None,
        pnl_pips: Optional[float] = None,
        confidence: float = 0.0,
        tags: Optional[List[str]] = None,
        context_hash: str = "",
        audit_ref: str = ""
    ) -> int:
        """Écrit un épisode — retourne l'ID."""
        timestamp = datetime.now(timezone.utc).isoformat()
        
        with self._get_conn() as conn:
            cur = conn.execute("""
                INSERT INTO episodic (timestamp, episode_type, payload, outcome, pnl_pips,
                                     confidence, tags, context_hash, audit_ref)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                timestamp, episode_type, json.dumps(payload), outcome, pnl_pips,
                confidence, json.dumps(tags or []), context_hash, audit_ref
            ))
            return cur.lastrowid
    
    def write_episodes_batch(self, episodes: List[Dict]) -> List[int]:
        """Écriture batch pour performance."""
        ids = []
        with self._get_conn() as conn:
            for ep in episodes:
                cur = conn.execute("""
                    INSERT INTO episodic (timestamp, episode_type, payload, outcome, pnl_pips,
                                         confidence, tags, context_hash, audit_ref)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    ep.get("timestamp", datetime.now(timezone.utc).isoformat()),
                    ep["episode_type"], json.dumps(ep.get("payload", {})),
                    ep.get("outcome"), ep.get("pnl_pips"), ep.get("confidence", 0),
                    json.dumps(ep.get("tags", [])), ep.get("context_hash", ""),
                    ep.get("audit_ref", "")
                ))
                ids.append(cur.lastrowid)
        return ids
    
    def query_episodes(
        self,
        episode_type: Optional[str] = None,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        outcome: Optional[str] = None,
        context_hash: Optional[str] = None,
        limit: int = 1000,
        offset: int = 0
    ) -> List[Dict]:
        """Recherche épisodes avec filtres."""
        conditions = []
        params = []
        
        if episode_type:
            conditions.append("episode_type = ?")
            params.append(episode_type)
        if start_time:
            conditions.append("timestamp >= ?")
            params.append(start_time)
        if end_time:
            conditions.append("timestamp <= ?")
            params.append(end_time)
        if outcome:
            conditions.append("outcome = ?")
            params.append(outcome)
        if context_hash:
            conditions.append("context_hash = ?")
            params.append(context_hash)
        
        where = "WHERE " + " AND ".join(conditions) if conditions else ""
        
        with self._get_conn() as conn:
            rows = conn.execute(f"""
                SELECT * FROM episodic {where}
                ORDER BY timestamp DESC
                LIMIT ? OFFSET ?
            """, params + [limit, offset]).fetchall()
            
            return [dict(r) for r in rows]
    
    def update_episode_outcome(self, episode_id: int, outcome: str, pnl_pips: Optional[float] = None):
        """Met à jour le résultat d'un épisode (trade clos)."""
        with self._get_conn() as conn:
            conn.execute("""
                UPDATE episodic SET outcome = ?, pnl_pips = ? WHERE id = ?
            """, (outcome, pnl_pips, episode_id))
    
    def get_episode(self, episode_id: int) -> Optional[Dict]:
        with self._get_conn() as conn:
            row = conn.execute("SELECT * FROM episodic WHERE id = ?", (episode_id,)).fetchone()
            return dict(row) if row else None
    
    # ═══════════════════════════════════════════════════════════════════════
    # SEMANTIC
    # ═══════════════════════════════════════════════════════════════════════
    
    def write_semantic(
        self,
        category: str,
        key: str,
        value: Dict,
        confidence: float = 0.5,
        tags: Optional[List[str]] = None,
        source_episodes: Optional[List[int]] = None
    ) -> bool:
        """Écrit ou met à jour une connaissance sémantique (upsert)."""
        now = datetime.now(timezone.utc).isoformat()
        
        with self._get_conn() as conn:
            # Vérifier si existe
            row = conn.execute("SELECT id, confidence, evidence_count, version FROM semantic WHERE key = ?", (key,)).fetchone()
            
            if row:
                # Mise à jour : moyenne pondérée confiance
                old_conf = row["confidence"]
                old_evidence = row["evidence_count"]
                new_evidence = old_evidence + 1
                new_conf = (old_conf * old_evidence + confidence) / new_evidence
                
                conn.execute("""
                    UPDATE semantic SET
                        value = ?, confidence = ?, evidence_count = ?,
                        updated_at = ?, last_validated = ?,
                        source_episodes = ?, tags = ?, version = version + 1
                    WHERE key = ?
                """, (
                    json.dumps(value), new_conf, new_evidence,
                    datetime.now(timezone.utc).isoformat(),
                    datetime.now(timezone.utc).isoformat(),
                    json.dumps(source_episodes or []),
                    json.dumps(tags or []),
                    key
                ))
                return True
            else:
                # Insertion
                conn.execute("""
                    INSERT INTO semantic (category, key, value, confidence, evidence_count,
                                         created_at, updated_at, last_validated,
                                         source_episodes, tags)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    category, key, json.dumps(value), confidence, 1,
                    now, now, now,
                    json.dumps(source_episodes or []),
                    json.dumps(tags or [])
                ))
                return True
    
    def get_semantic(self, key: str) -> Optional[Dict]:
        with self._get_conn() as conn:
            row = conn.execute("SELECT * FROM semantic WHERE key = ?", (key,)).fetchone()
            return dict(row) if row else None
    
    def query_semantic(
        self,
        category: Optional[str] = None,
        min_confidence: float = 0.0,
        tags: Optional[List[str]] = None,
        limit: int = 100
    ) -> List[Dict]:
        conditions = ["confidence >= ?"]
        params = [min_confidence]
        
        if category:
            conditions.append("category = ?")
            params.append(category)
        
        where = "WHERE " + " AND ".join(conditions)
        
        with self._get_conn() as conn:
            rows = conn.execute(f"""
                SELECT * FROM semantic {where}
                ORDER BY confidence DESC, evidence_count DESC
                LIMIT ?
            """, params + [limit]).fetchall()
            return [dict(r) for r in rows]
    
    def contradict_semantic(self, key: str, confidence: float = 0.5) -> bool:
        """Enregistre une contradiction → baisse confiance."""
        with self._get_conn() as conn:
            row = conn.execute("SELECT confidence, contradict_count, version FROM semantic WHERE key = ?", (key,)).fetchone()
            if not row:
                return False
            
            old_conf = row["confidence"]
            old_contradict = row["contradict_count"]
            new_contradict = old_contradict + 1
            # Baisse confiance proportionnelle
            new_conf = max(0.01, old_conf * 0.8)
            
            conn.execute("""
                UPDATE semantic SET
                    confidence = ?, contradict_count = ?,
                    updated_at = ?, version = version + 1
                WHERE key = ?
            """, (
                new_conf, new_contradict,
                datetime.now(timezone.utc).isoformat(),
                key
            ))
            return True
    
    # ═══════════════════════════════════════════════════════════════════════
    # PROCEDURAL
    # ═══════════════════════════════════════════════════════════════════════
    
    def write_procedural(
        self,
        skill_name: str,
        skill_type: str,
        params: Dict,
        code_ref: str = "",
        performance: Optional[Dict] = None,
        dependencies: Optional[List[str]] = None
    ) -> bool:
        """Écrit ou met à jour un skill procédural."""
        now = datetime.now(timezone.utc).isoformat()
        
        with self._get_conn() as conn:
            row = conn.execute("SELECT id FROM procedural WHERE skill_name = ?", (skill_name,)).fetchone()
            
            if row:
                conn.execute("""
                    UPDATE procedural SET
                        skill_type = ?, params = ?, code_ref = ?, performance = ?,
                        updated_at = ?, version = version + 1, dependencies = ?
                    WHERE skill_name = ?
                """, (
                    skill_type, json.dumps(params), code_ref, json.dumps(performance or {}),
                    now, json.dumps(dependencies or []), skill_name
                ))
            else:
                conn.execute("""
                    INSERT INTO procedural (skill_name, skill_type, params, code_ref,
                                           performance, created_at, updated_at, dependencies)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    skill_name, skill_type, json.dumps(params), code_ref,
                    json.dumps(performance or {}), now, now,
                    json.dumps(dependencies or [])
                ))
            return True
    
    def record_skill_use(self, skill_name: str, success: bool, performance_delta: Optional[Dict] = None):
        """Enregistre utilisation d'un skill (succès/échec + perf)."""
        with self._get_conn() as conn:
            if success:
                conn.execute("""
                    UPDATE procedural SET
                        success_count = success_count + 1,
                        last_used = ?,
                        updated_at = ?
                    WHERE skill_name = ?
                """, (datetime.now(timezone.utc).isoformat(), datetime.now(timezone.utc).isoformat(), skill_name))
            else:
                conn.execute("""
                    UPDATE procedural SET
                        failure_count = failure_count + 1,
                        last_used = ?,
                        updated_at = ?
                    WHERE skill_name = ?
                """, (datetime.now(timezone.utc).isoformat(), datetime.now(timezone.utc).isoformat(), skill_name))
            
            if performance_delta:
                row = conn.execute("SELECT performance FROM procedural WHERE skill_name = ?", (skill_name,)).fetchone()
                if row:
                    perf = json.loads(row["performance"] or "{}")
                    perf.update(performance_delta)
                    conn.execute("""
                        UPDATE procedural SET performance = ?, updated_at = ?
                        WHERE skill_name = ?
                    """, (json.dumps(perf), datetime.now(timezone.utc).isoformat(), skill_name))
    
    def get_procedural(self, skill_name: str) -> Optional[Dict]:
        with self._get_conn() as conn:
            row = conn.execute("SELECT * FROM procedural WHERE skill_name = ?", (skill_name,)).fetchone()
            return dict(row) if row else None
    
    def get_active_skills(self, skill_type: Optional[str] = None) -> List[Dict]:
        conditions = ["is_active = 1"]
        params = []
        if skill_type:
            conditions.append("skill_type = ?")
            params.append(skill_type)
        
        with self._get_conn() as conn:
            rows = conn.execute(f"""
                SELECT * FROM procedural WHERE {" AND ".join(conditions)}
                ORDER BY success_count DESC, failure_count ASC
            """, params).fetchall()
            return [dict(r) for r in rows]
    
    # ═══════════════════════════════════════════════════════════════════════
    # META & UTILS
    # ═══════════════════════════════════════════════════════════════════════
    
    def set_meta(self, key: str, value: Any):
        with self._get_conn() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO meta (key, value, updated_at)
                VALUES (?, ?, ?)
            """, (key, json.dumps(value), datetime.now(timezone.utc).isoformat()))
    
    def get_meta(self, key: str, default: Any = None) -> Any:
        with self._get_conn() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
            return json.loads(row["value"]) if row else default
    
    def get_stats(self) -> Dict:
        with self._get_conn() as conn:
            stats = {}
            for table in ["episodic", "semantic", "procedural"]:
                row = conn.execute(f"SELECT COUNT(*) as cnt FROM {table}").fetchone()
                stats[f"{table}_count"] = row["cnt"] if row else 0
            
            # Episodic par type
            rows = conn.execute("""
                SELECT episode_type, COUNT(*) as cnt 
                FROM episodic GROUP BY episode_type
            """).fetchall()
            stats["episodic_by_type"] = {r["episode_type"]: r["cnt"] for r in rows}
            
            # Semantic par catégorie
            rows = conn.execute("""
                SELECT category, COUNT(*) as cnt, AVG(confidence) as avg_conf
                FROM semantic GROUP BY category
            """).fetchall()
            stats["semantic_by_category"] = {
                r["category"]: {"count": r["cnt"], "avg_confidence": round(r["avg_conf"], 3)}
                for r in rows
            }
            
            # Procedural stats
            rows = conn.execute("""
                SELECT skill_type, COUNT(*) as cnt,
                       SUM(success_count) as total_success,
                       SUM(failure_count) as total_fail
                FROM procedural WHERE is_active = 1 GROUP BY skill_type
            """).fetchall()
            stats["procedural_by_type"] = {
                r["skill_type"]: {"count": r["cnt"], "success": r["total_success"], "fail": r["total_fail"]}
                for r in rows
            }
            
            return stats
    
    def cleanup_old(self, episodic_days: int = EPISODIC_RETENTION_DAYS,
                    semantic_days: int = SEMANTIC_RETENTION_DAYS,
                    procedural_days: int = PROCEDURAL_RETENTION_DAYS):
        """Nettoie les vieilles entrées (sauf knowledge validé haute confiance)."""
        cutoff_ep = (datetime.now(timezone.utc) - timedelta(days=episodic_days)).isoformat()
        cutoff_sem = (datetime.now(timezone.utc) - timedelta(days=semantic_days)).isoformat()
        cutoff_proc = (datetime.now(timezone.utc) - timedelta(days=procedural_days)).isoformat()
        
        with self._get_conn() as conn:
            # Episodic: tout ce qui est ancien
            conn.execute("DELETE FROM episodic WHERE timestamp < ?", (cutoff_ep,))
            
            # Semantic: seulement basse confiance (< 0.3) et non validée récemment
            conn.execute("""
                DELETE FROM semantic 
                WHERE updated_at < ? AND confidence < 0.3
            """, (cutoff_sem,))
            
            # Procedural: inactifs et anciens
            conn.execute("""
                DELETE FROM procedural 
                WHERE updated_at < ? AND is_active = 0
            """, (cutoff_proc,))
    
    def export_for_audit(self, output_path: str, start_time: Optional[str] = None) -> int:
        """Export complet pour audit R9 (bit-à-bit reproductible)."""
        data = {
            "export_timestamp": datetime.now(timezone.utc).isoformat(),
            "episodic": self.query_episodes(limit=100000, start_time=start_time),
            "semantic": self.query_semantic(limit=100000),
            "procedural": self.get_active_skills(),
            "stats": self.get_stats(),
        }
        
        with open(output_path, "w") as f:
            json.dump(data, f, indent=2, default=str)
        
        return len(data["episodic"]) + len(data["semantic"]) + len(data["procedural"])


# ─── Factory & High-Level API ──────────────────────────────────────────────

class V10Memory:
    """
    API haut niveau pour l'agent V10.
    Fournit méthodes sémantiques : remember(), recall(), learn(), skill().
    """
    
    def __init__(self, db_path: str = MEMORY_DB_PATH):
        self.store = MemoryStore(db_path)
    
    # --- Episodic ---
    def remember_trade(self, trade_data: Dict, episode_id: Optional[int] = None) -> int:
        """Enregistre un trade (open ou close)."""
        ep_type = EpisodeType.TRADE_CLOSE.value if trade_data.get("outcome") else EpisodeType.TRADE_OPEN.value
        
        tags = ["trade", trade_data.get("pair", ""), trade_data.get("direction", "")]
        context_hash = self._compute_context_hash(trade_data)
        
        return self.store.write_episode(
            episode_type=ep_type,
            payload=trade_data,
            outcome=trade_data.get("outcome"),
            pnl_pips=trade_data.get("pnl_pips"),
            confidence=trade_data.get("confidence", 0.0),
            tags=tags,
            context_hash=context_hash,
            audit_ref=trade_data.get("audit_ref", "")
        )
    
    def remember_signal(self, signal_data: Dict, filtered: bool = False) -> int:
        ep_type = EpisodeType.SIGNAL_FILTERED.value if filtered else EpisodeType.SIGNAL_GENERATED.value
        return self.store.write_episode(
            episode_type=ep_type,
            payload=signal_data,
            confidence=signal_data.get("confidence", 0.0),
            tags=["signal", signal_data.get("pair", ""), signal_data.get("direction", "")],
            context_hash=self._compute_context_hash(signal_data)
        )
    
    def remember_decision(self, decision_data: Dict) -> int:
        return self.store.write_episode(
            episode_type=EpisodeType.DECISION_MADE.value,
            payload=decision_data,
            confidence=decision_data.get("confidence", 0.0),
            tags=["decision"],
            context_hash=self._compute_context_hash(decision_data),
            audit_ref=decision_data.get("audit_ref", "")
        )
    
    def remember_calibration(self, cal_data: Dict) -> int:
        return self.store.write_episode(
            episode_type=EpisodeType.CALIBRATION_RUN.value,
            payload=cal_data,
            tags=["calibration"],
            context_hash="calibration"
        )
    
    def close_trade(self, episode_id: int, outcome: str, pnl_pips: float):
        self.store.update_episode_outcome(episode_id, outcome, pnl_pips)
    
    # --- Semantic ---
    def learn_pattern(self, pattern_key: str, pattern_data: Dict, confidence: float = 0.7,
                      source_episodes: Optional[List[int]] = None) -> bool:
        return self.store.write_semantic(
            category=SemanticCategory.PATTERN.value,
            key=f"pattern:{pattern_key}",
            value=pattern_data,
            confidence=confidence,
            tags=["pattern"],
            source_episodes=source_episodes
        )
    
    def learn_threshold(self, threshold_key: str, threshold_data: Dict,
                        confidence: float = 0.8, source_episodes: Optional[List[int]] = None) -> bool:
        return self.store.write_semantic(
            category=SemanticCategory.THRESHOLD.value,
            key=f"threshold:{threshold_key}",
            value=threshold_data,
            confidence=confidence,
            tags=["threshold"],
            source_episodes=source_episodes
        )
    
    def learn_pair_behavior(self, pair: str, behavior_data: Dict,
                            confidence: float = 0.6, source_episodes: Optional[List[int]] = None) -> bool:
        return self.store.write_semantic(
            category=SemanticCategory.PAIR_BEHAVIOR.value,
            key=f"pair_behavior:{pair}",
            value=behavior_data,
            confidence=confidence,
            tags=[pair, "behavior"],
            source_episodes=source_episodes
        )
    
    def recall(self, category: str, min_confidence: float = 0.5, limit: int = 10) -> List[Dict]:
        return self.store.query_semantic(category=category, min_confidence=min_confidence, limit=limit)
    
    def recall_pattern(self, pattern_key: str) -> Optional[Dict]:
        return self.store.get_semantic(f"pattern:{pattern_key}")
    
    def contradict(self, key: str, confidence: float = 0.5) -> bool:
        return self.store.contradict_semantic(key, confidence)
    
    # --- Procedural ---
    def register_skill(self, skill_name: str, skill_type: str, params: Dict,
                       code_ref: str = "", dependencies: Optional[List[str]] = None) -> bool:
        return self.store.write_procedural(
            skill_name=skill_name,
            skill_type=skill_type,
            params=params,
            code_ref=code_ref,
            dependencies=dependencies
        )
    
    def use_skill(self, skill_name: str, success: bool, performance_delta: Optional[Dict] = None):
        self.store.record_skill_use(skill_name, success, performance_delta)
    
    def get_skill(self, skill_name: str) -> Optional[Dict]:
        return self.store.get_procedural(skill_name)
    
    def get_best_skills(self, skill_type: str, limit: int = 5) -> List[Dict]:
        skills = self.store.get_active_skills(skill_type)
        return skills[:limit]
    
    # --- Utils ---
    def _compute_context_hash(self, data: Dict) -> str:
        """Hash contextuel pour grouper épisodes liés."""
        import hashlib
        # Extraire features contextuelles clés
        pair = data.get("pair", "")
        tf = data.get("tf_chart", data.get("timeframe", ""))
        regime = data.get("regime", data.get("market_regime", ""))
        session = data.get("session", "")
        ctx = f"{pair}|{tf}|{regime}|{session}"
        return hashlib.md5(ctx.encode()).hexdigest()[:16]
    
    def stats(self) -> Dict:
        return self.store.get_stats()
    
    def cleanup(self):
        self.store.cleanup_old()
    
    def audit_export(self, path: str, start_time: Optional[str] = None) -> int:
        return self.store.export_for_audit(path, start_time)


# ─── Factory ────────────────────────────────────────────────────────────────

def create_memory(db_path: str = MEMORY_DB_PATH) -> V10Memory:
    return V10Memory(db_path)


__all__ = [
    "MemoryStore",
    "V10Memory",
    "EpisodicMemory",
    "SemanticMemory",
    "ProceduralMemory",
    "EpisodeType",
    "SemanticCategory",
    "ProceduralSkill",
    "MemoryType",
    "create_memory",
    "MEMORY_DB_PATH",
]