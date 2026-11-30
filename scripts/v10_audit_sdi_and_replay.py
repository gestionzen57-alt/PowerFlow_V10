#!/usr/bin/env python3
"""
V10 SDI TCSWL 600+ Audit & Replay Generator
Lecture seule stricte - ?mode=ro, PRAGMA table_info, IDENTITE TF stricte.
"""
import sqlite3
import os
import sys
import argparse
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from datetime import datetime, timezone, timedelta
from pathlib import Path

DB_PATH = "D:/Projet/V10/data/v10_closed.db"
BACKUP_ROOT = "D:/Backup_V10"
EXPORT_DIR = Path("D:/Projet/V10/exports/replay")
EXPORT_DIR.mkdir(parents=True, exist_ok=True)

TF_TARGETS = ['closed_m1', 'closed_m5', 'closed_m15']
SYMBOL = 'GBPUSD'
FORCES = ['f_usd', 'f_eur', 'f_gbp', 'f_jpy', 'f_cad', 'f_chf', 'f_aud', 'f_nzd']
PAIRS = ['f_gbp', 'f_usd', 'f_eur']
CURRENCIES = ['f_usd', 'f_eur', 'f_gbp', 'f_jpy', 'f_cad', 'f_chf', 'f_aud', 'f_nzd']

TF_REPLAY_CONFIG = [
    ('closed_h1', 36, 'H1'),
    ('closed_m30', 24, 'M30'),
    ('closed_m15', 12, 'M15'),
    ('closed_m5', 8, 'M5'),
]

TF_HTF_CONFIG = [
    ('closed_w1', 52, 'W1'),
    ('closed_d1', 60, 'D1'),
    ('closed_h4', 60, 'H4'),
]

TF_SCALP_CONFIG = [
    ('closed_m15', 24, 'M15'),
    ('closed_m5', 36, 'M5'),
    ('closed_m1', 90, 'M1'),
]

def connect_ro(path):
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5.0)

def load_tf(conn, tf, hours=10):
    cur = conn.cursor()
    now_ts = int(datetime.now(timezone.utc).timestamp())
    cutoff = int((datetime.now(timezone.utc) - timedelta(hours=hours)).timestamp())
    cols = ','.join(['bar_time', 'close'] + FORCES + ['fatman_gap'])
    cur.execute(f"""
        SELECT {cols} FROM {tf}
        WHERE symbol = ? AND bar_time >= ? AND bar_time <= ?
        ORDER BY bar_time
    """, (SYMBOL, cutoff, now_ts + 300))
    rows = cur.fetchall()
    if not rows:
        return None
    dt = np.dtype([('t', 'i8'), ('close', 'f8')] + [(f, 'f8') for f in FORCES] + [('gap', 'f8')])
    arr = np.array(rows, dtype=dt)
    return arr

def load_tf_for_replay(conn, tf, hours):
    """Charge les données pour le replay avec filtrage timestamps futurs."""
    return load_tf(conn, tf, hours)

def audit_boite_noire(conn, tf):
    cur = conn.cursor()
    cols = ','.join(['bar_time'] + FORCES)
    cur.execute(f"SELECT {cols} FROM {tf} WHERE symbol = ? ORDER BY bar_time", (SYMBOL,))
    rows = cur.fetchall()
    if not rows:
        return {}
    arr = np.array(rows)
    forces = arr[:, 1:]
    n_candles = len(forces)
    results = {'tf': tf, 'n_candles': n_candles}
    sums = forces.sum(axis=1)
    results['sum_min'] = float(sums.min())
    results['sum_max'] = float(sums.max())
    results['sum_mean'] = float(sums.mean())
    results['sum_std'] = float(sums.std())
    for f in PAIRS:
        idx = FORCES.index(f)
        vals = forces[:, idx]
        results[f'{f}_q05'] = float(np.percentile(vals, 5))
        results[f'{f}_q10'] = float(np.percentile(vals, 10))
        results[f'{f}_q50'] = float(np.percentile(vals, 50))
        results[f'{f}_q90'] = float(np.percentile(vals, 90))
        results[f'{f}_q95'] = float(np.percentile(vals, 95))
        results[f'{f}_eq_0'] = int(np.sum(np.abs(vals) < 1e-9))
        results[f'{f}_eq_100'] = int(np.sum(np.abs(vals - 100.0) < 1e-9))
    diff_gbp_usd = forces[:, FORCES.index('f_gbp')] - forces[:, FORCES.index('f_usd')]
    results['gbp_usd_q05'] = float(np.percentile(diff_gbp_usd, 5))
    results['gbp_usd_q10'] = float(np.percentile(diff_gbp_usd, 10))
    results['gbp_usd_q50'] = float(np.percentile(diff_gbp_usd, 50))
    results['gbp_usd_q90'] = float(np.percentile(diff_gbp_usd, 90))
    results['gbp_usd_q95'] = float(np.percentile(diff_gbp_usd, 95))
    return results

def find_latest_backup():
    if not os.path.exists(BACKUP_ROOT):
        return None
    dirs = [d for d in os.listdir(BACKUP_ROOT) if d.startswith('data_')]
    if not dirs:
        return None
    dirs.sort(reverse=True)
    for d in dirs:
        p = os.path.join(BACKUP_ROOT, d, 'v10_closed.db')
        if os.path.exists(p):
            return p
    return None

def anti_repaint_check(conn_main, conn_backup, tf):
    if conn_backup is None:
        return {'tf': tf, 'status': 'no_backup', 'max_diff': 0.0, 'mean_diff': 0.0}
    cur_main = conn_main.cursor()
    cur_back = conn_backup.cursor()
    cols = ','.join(['bar_time', 'close'] + FORCES)
    cur_main.execute(f"SELECT {cols} FROM {tf} WHERE symbol = ? ORDER BY bar_time", (SYMBOL,))
    cur_back.execute(f"SELECT {cols} FROM {tf} WHERE symbol = ? ORDER BY bar_time", (SYMBOL,))
    main_rows = {r[0]: r for r in cur_main.fetchall()}
    back_rows = {r[0]: r for r in cur_back.fetchall()}
    common = set(main_rows.keys()) & set(back_rows.keys())
    if not common:
        return {'tf': tf, 'status': 'no_common', 'max_diff': 0.0, 'mean_diff': 0.0}
    diffs = []
    for bt in common:
        m = main_rows[bt]
        b = back_rows[bt]
        for i in range(1, len(m)):
            d = abs(m[i] - b[i])
            if d > 1e-6:
                diffs.append(d)
    return {
        'tf': tf,
        'status': 'ok' if not diffs else 'MISMATCH',
        'max_diff': float(max(diffs)) if diffs else 0.0,
        'mean_diff': float(np.mean(diffs)) if diffs else 0.0,
        'mismatch_count': len(diffs)
    }

def forming_closed_gap(conn, tf):
    forming_tf = tf.replace('closed_', 'forming_')
    cur = conn.cursor()
    cols = ','.join(['bar_time', 'close'] + FORCES)
    cur.execute(f"SELECT {cols} FROM {tf} WHERE symbol = ? ORDER BY bar_time", (SYMBOL,))
    closed_rows = {r[0]: r for r in cur.fetchall()}
    try:
        cur.execute(f"SELECT {cols} FROM {forming_tf} WHERE symbol = ? ORDER BY bar_time", (SYMBOL,))
        forming_rows = {r[0]: r for r in cur.fetchall()}
    except sqlite3.OperationalError:
        return {'tf': tf, 'status': 'unavailable', 'mean_abs_gap': None, 'max_abs_gap': None}
    common = set(closed_rows.keys()) & set(forming_rows.keys())
    if not common:
        return {'tf': tf, 'status': 'no_common', 'mean_abs_gap': None, 'max_abs_gap': None}
    gaps = []
    for bt in common:
        c = closed_rows[bt]
        f = forming_rows[bt]
        for i in range(1, len(c)):
            gaps.append(abs(c[i] - f[i]))
    return {
        'tf': tf,
        'status': 'ok',
        'mean_abs_gap': float(np.mean(gaps)) if gaps else 0.0,
        'max_abs_gap': float(max(gaps)) if gaps else 0.0
    }

def variance_bias(conn, tf):
    cur = conn.cursor()
    cols = ','.join(['bar_time'] + FORCES)
    cur.execute(f"SELECT {cols} FROM {tf} WHERE symbol = ? ORDER BY bar_time", (SYMBOL,))
    rows = cur.fetchall()
    if len(rows) < 2:
        return {}
    arr = np.array(rows)
    forces = arr[:, 1:]
    diffs = np.diff(forces, axis=0)
    results = {'tf': tf}
    for i, f in enumerate(CURRENCIES):
        results[f'std_diff_{f}'] = float(diffs[:, i].std())
    gbp_idx = CURRENCIES.index('f_gbp')
    for i, f in enumerate(CURRENCIES):
        if f == 'f_gbp':
            continue
        corr = np.corrcoef(diffs[:, gbp_idx], diffs[:, i])[0, 1]
        results[f'corr_gbp_{f}'] = float(corr) if not np.isnan(corr) else 0.0
    diff_gbp_usd = diffs[:, CURRENCIES.index('f_gbp')] - diffs[:, CURRENCIES.index('f_usd')]
    cur.execute(f"SELECT bar_time, close FROM {tf} WHERE symbol = ? ORDER BY bar_time", (SYMBOL,))
    closes = np.array([r[1] for r in cur.fetchall()])
    if len(closes) > 1:
        diff_close = np.diff(closes)
        corr_t = np.corrcoef(diff_gbp_usd[:-1], diff_close[:-1])[0, 1] if len(diff_gbp_usd) > 1 else 0
        corr_t1 = np.corrcoef(diff_gbp_usd[1:], diff_close[:-1])[0, 1] if len(diff_gbp_usd) > 1 else 0
        results['corr_dgbpusd_close_t'] = float(corr_t) if not np.isnan(corr_t) else 0.0
        results['corr_dgbpusd_close_t1'] = float(corr_t1) if not np.isnan(corr_t1) else 0.0
    return results

def compute_tf_state(arr):
    """Calcule l'état (CONG/DGAP/SIMPLE), dGBP, dUSD, EUR-GBP, G-U, Panier pour le dernier point."""
    if arr is None or len(arr) < 2:
        return None
    gbp = arr['f_gbp']
    usd = arr['f_usd']
    eur = arr['f_eur']
    close = arr['close']
    gap = arr['gap']
    t = arr['t']

    dgbp = float(gbp[-1] - gbp[-2])
    dusd = float(usd[-1] - usd[-2])
    eurgbp = float(eur[-1] - gbp[-1])
    last_gap = float(gap[-1])
    last_gu = float(gbp[-1] - usd[-1])
    panier_gap = float(gap[-1])
    last_close = float(close[-1])
    last_t = datetime.fromtimestamp(int(t[-1]), tz=timezone.utc).strftime('%Y-%m-%d %H:%M')

    state = 'SIMPLE'
    if dgbp * dusd > 0:
        state = 'CONG'
    elif dgbp * dusd < 0 and abs(dgbp) > 0.1 and abs(dusd) > 0.1:
        state = 'DGAP'

    return {
        'time': last_t,
        'close': last_close,
        'gbp': float(gbp[-1]),
        'usd': float(usd[-1]),
        'gap': last_gap,
        'gu': last_gu,
        'panier': panier_gap,
        'dgbp': dgbp,
        'dusd': dusd,
        'eur_gbp': eurgbp,
        'state': state
    }

def load_last_20_m15(conn):
    cur = conn.cursor()
    cur.execute("""
        SELECT bar_time, close, f_gbp, f_usd, fatman_gap
        FROM closed_m15 WHERE symbol = ?
        ORDER BY bar_time DESC LIMIT 20
    """, (SYMBOL,))
    rows = cur.fetchall()[::-1]
    out = []
    for i, r in enumerate(rows):
        bt, close, gbp, usd, gap = r
        dt = datetime.fromtimestamp(bt, tz=timezone.utc).strftime('%H:%M')
        if i == 0:
            dgbp = 0.0
            dusd = 0.0
        else:
            dgbp = float(gbp - rows[i-1][2])
            dusd = float(usd - rows[i-1][3])
        gbp_rank = 0
        cur2 = conn.cursor()
        cur2.execute("SELECT f_gbp FROM closed_m15 WHERE bar_time = ? AND symbol = ?", (bt, SYMBOL))
        row = cur2.fetchone()
        if row:
            cur2.execute("SELECT COUNT(*) FROM closed_m15 WHERE bar_time = ? AND f_gbp > ?", (bt, row[0]))
            gbp_rank = 9 - cur2.fetchone()[0]
        state = 'SIMPLE'
        if dgbp * dusd > 0:
            state = 'CONG'
        elif dgbp * dusd < 0 and abs(dgbp) > 0.1 and abs(dusd) > 0.1:
            state = 'DGAP'
        out.append((dt, close, gbp, usd, gap, dgbp, dusd, gbp_rank, state))
    return out

def generate_4tf_replay_plot(conn):
    """Génère la planche 4-TF juxtaposee en grille 2x2 paysage."""
    tf_data = {}
    for tf_name, hours, label in TF_REPLAY_CONFIG:
        arr = load_tf_for_replay(conn, tf_name, hours)
        if arr is not None and len(arr) > 0:
            tf_data[label] = arr

    if len(tf_data) < 4:
        print("Donnees insuffisantes pour planche 4-TF")
        return None

    fig = plt.figure(figsize=(20, 12), facecolor='#1a1a2e')
    gs = fig.add_gridspec(2, 2, hspace=0.15, wspace=0.12)

    positions = {
        'H1': (0, 0),
        'M30': (0, 1),
        'M15': (1, 0),
        'M5': (1, 1),
    }

    for label, (row, col) in positions.items():
        if label not in tf_data:
            continue
        arr = tf_data[label]

        t = [datetime.fromtimestamp(int(x), tz=timezone.utc) for x in arr['t']]
        close = arr['close']
        gbp = arr['f_gbp']
        usd = arr['f_usd']
        eur = arr['f_eur']
        gap = arr['gap']

        dgbp = np.diff(gbp, prepend=gbp[0])
        dusd = np.diff(usd, prepend=usd[0])

        congestion = (dgbp * dusd) > 0

        p75_gbp = np.percentile(np.abs(dgbp), 75)
        p75_usd = np.percentile(np.abs(dusd), 75)
        strong_dgap = ((dgbp * dusd) < 0) & (np.abs(dgbp) > p75_gbp) & (np.abs(dusd) > p75_usd)

        ax_price = fig.add_subplot(gs[row, col])
        ax_force = fig.add_subplot(gs[row, col], sharex=ax_price)

        ax_price.plot(t, close, color='#ffaa00', linewidth=0.7)
        ax_price.set_facecolor('#16213e')
        ax_price.tick_params(colors='#e0e0e0', labelsize=7)
        for spine in ax_price.spines.values():
            spine.set_color('#3d4a6b')
        ax_price.grid(True, alpha=0.15, color='#3d4a6b')
        ax_price.set_ylabel(f'{label} Close', color='#e0e0e0', fontsize=8)
        ax_price.xaxis.set_tick_params(rotation=30)

        for i, c in enumerate(congestion):
            if c and i < len(t) - 1:
                ax_force.axvspan(t[i], t[i+1], alpha=0.08, color='gray')

        for i, d in enumerate(strong_dgap):
            if d:
                ax_force.plot(t[i], gbp[i], 'v', color='#ff4444', markersize=3, alpha=0.8)

        ax_force.plot(t, gbp, color='#FF8C00', linewidth=1.8, label='GBP')
        ax_force.plot(t, usd, color='#00FFFF', linewidth=1.8, label='USD')
        ax_force.plot(t, eur, color='#7CFC00', linewidth=1.2, linestyle='--', alpha=0.85, label='EUR')

        ax_force.axhline(y=30, color='#555555', linewidth=0.6, linestyle=':')
        ax_force.axhline(y=50, color='#555555', linewidth=0.4, linestyle='-')
        ax_force.axhline(y=70, color='#555555', linewidth=0.6, linestyle=':')

        ax_force.set_facecolor('#16213e')
        ax_force.tick_params(colors='#e0e0e0', labelsize=7)
        for spine in ax_force.spines.values():
            spine.set_color('#3d4a6b')
        ax_force.grid(True, alpha=0.15, color='#3d4a6b')
        ax_force.set_ylabel(f'{label} Forces', color='#e0e0e0', fontsize=8)
        ax_force.set_ylim(0, 100)
        ax_force.legend(loc='upper left', fontsize=6, facecolor='#16213e', edgecolor='#3d4a6b', labelcolor='#e0e0e0', ncol=3)

        last_state = compute_tf_state(arr)
        if last_state:
            title = f"{label} | GBP {last_state['gbp']:.1f} vs USD {last_state['usd']:.1f} | G-U {last_state['gu']:+.1f} Panier {last_state['panier']:.1f} | dGBP {last_state['dgbp']:+.1f} dUSD {last_state['dusd']:+.1f}"
            ax_price.set_title(title, color='#e0e0e0', fontsize=9, pad=4)

    plt.suptitle('V10 SDI TCSWL 600+ Replay 4-TF (H1/M30/M15/M5) — IDENTITE TF STRICTE',
                 color='#e0e0e0', fontsize=12, y=0.98)

    png_path = EXPORT_DIR / "replay_gbpusd_4tf_latest.png"
    plt.savefig(png_path, dpi=150, facecolor='#1a1a2e', bbox_inches='tight')
    plt.close()
    return png_path

def generate_htf_replay_plot(conn):
    """Génère la planche Macro HTF : W1, D1, H4 en grille 1x3 paysage."""
    tf_data = {}
    for tf_name, n_bars, label in TF_HTF_CONFIG:
        cur = conn.cursor()
        cols = ','.join(['bar_time', 'close', 'high', 'low'] + FORCES + ['fatman_gap'])
        cur.execute(f"""
            SELECT {cols} FROM {tf_name}
            WHERE symbol = ? AND bar_time <= ?
            ORDER BY bar_time DESC LIMIT ?
        """, (SYMBOL, int(datetime.now(timezone.utc).timestamp()), n_bars))
        rows = cur.fetchall()[::-1]
        if rows:
            dt = np.dtype([('t', 'i8'), ('close', 'f8'), ('high', 'f8'), ('low', 'f8')] + [(f, 'f8') for f in FORCES] + [('gap', 'f8')])
            tf_data[label] = np.array(rows, dtype=dt)

    if len(tf_data) < 3:
        print("Donnees insuffisantes pour planche HTF")
        return None

    fig = plt.figure(figsize=(21, 7), facecolor='#1a1a2e')
    gs = fig.add_gridspec(2, 3, hspace=0.18, wspace=0.1, height_ratios=[1.5, 1])

    for col_idx, (label, arr) in enumerate(tf_data.items()):
        t = [datetime.fromtimestamp(int(x), tz=timezone.utc) for x in arr['t']]
        close = arr['close']
        high = arr['high']
        low = arr['low']
        gbp = arr['f_gbp']
        usd = arr['f_usd']
        eur = arr['f_eur']
        gap = arr['gap']

        dgbp = np.diff(gbp, prepend=gbp[0])
        dusd = np.diff(usd, prepend=usd[0])

        congestion = (dgbp * dusd) > 0

        p75_gbp = np.percentile(np.abs(dgbp), 75)
        p75_usd = np.percentile(np.abs(dusd), 75)
        strong_dgap = ((dgbp * dusd) < 0) & (np.abs(dgbp) > p75_gbp) & (np.abs(dusd) > p75_usd)

        # Top: Prix avec High/Low
        ax_price = fig.add_subplot(gs[0, col_idx])
        ax_price.plot(t, close, color='#ffaa00', linewidth=0.8)
        ax_price.plot(t, high, color='#555555', linewidth=0.4, alpha=0.6, label='High')
        ax_price.plot(t, low, color='#555555', linewidth=0.4, alpha=0.6, label='Low')
        ax_price.fill_between(t, low, high, color='#555555', alpha=0.05)
        ax_price.set_facecolor('#16213e')
        ax_price.tick_params(colors='#e0e0e0', labelsize=7)
        for spine in ax_price.spines.values():
            spine.set_color('#3d4a6b')
        ax_price.grid(True, alpha=0.15, color='#3d4a6b')
        ax_price.set_ylabel(f'{label} Close', color='#e0e0e0', fontsize=8)
        ax_price.xaxis.set_tick_params(rotation=30)

        # Bottom: Forces SDI
        ax_force = fig.add_subplot(gs[1, col_idx], sharex=ax_price)

        for i, c in enumerate(congestion):
            if c and i < len(t) - 1:
                ax_force.axvspan(t[i], t[i+1], alpha=0.08, color='gray')

        for i, d in enumerate(strong_dgap):
            if d:
                ax_force.plot(t[i], gbp[i], 'v', color='#ff4444', markersize=4, alpha=0.8)

        ax_force.plot(t, gbp, color='#FF8C00', linewidth=2.0, label='GBP')
        ax_force.plot(t, usd, color='#00FFFF', linewidth=2.0, label='USD')
        ax_force.plot(t, eur, color='#7CFC00', linewidth=1.4, linestyle='--', alpha=0.85, label='EUR')

        ax_force.axhline(y=30, color='#555555', linewidth=0.6, linestyle=':')
        ax_force.axhline(y=50, color='#555555', linewidth=0.4, linestyle='-')
        ax_force.axhline(y=70, color='#555555', linewidth=0.6, linestyle=':')

        ax_force.set_facecolor('#16213e')
        ax_force.tick_params(colors='#e0e0e0', labelsize=7)
        for spine in ax_force.spines.values():
            spine.set_color('#3d4a6b')
        ax_force.grid(True, alpha=0.15, color='#3d4a6b')
        ax_force.set_ylabel(f'{label} Forces', color='#e0e0e0', fontsize=8)
        ax_force.set_ylim(0, 100)
        ax_force.legend(loc='upper left', fontsize=6, facecolor='#16213e', edgecolor='#3d4a6b', labelcolor='#e0e0e0', ncol=3)

        last_state = compute_tf_state(arr)
        if last_state:
            title = f"{label} | Close {last_state['close']:.5f} | GBP {last_state['gbp']:.1f} vs USD {last_state['usd']:.1f} | G-U {last_state['gu']:+.1f} Panier {last_state['panier']:.1f}"
            ax_price.set_title(title, color='#e0e0e0', fontsize=9, pad=4)

    plt.suptitle('V10 SDI TCSWL 600+ Macro HTF (W1/D1/H4) — IDENTITE TF STRICTE',
                 color='#e0e0e0', fontsize=12, y=0.98)

    png_path = EXPORT_DIR / "replay_gbpusd_htf_latest.png"
    plt.savefig(png_path, dpi=150, facecolor='#1a1a2e', bbox_inches='tight')
    plt.close()
    return png_path

def generate_scalp_replay_plot(conn):
    """Génère la planche Microscope Scalp LTF : M15, M5, M1 en grille 1x3 paysage."""
    tf_data = {}
    for tf_name, n_bars, label in TF_SCALP_CONFIG:
        cur = conn.cursor()
        cols = ','.join(['bar_time', 'close', 'high', 'low'] + FORCES + ['fatman_gap'])
        cur.execute(f"""
            SELECT {cols} FROM {tf_name}
            WHERE symbol = ? AND bar_time <= ?
            ORDER BY bar_time DESC LIMIT ?
        """, (SYMBOL, int(datetime.now(timezone.utc).timestamp()), n_bars))
        rows = cur.fetchall()[::-1]
        if rows:
            dt = np.dtype([('t', 'i8'), ('close', 'f8'), ('high', 'f8'), ('low', 'f8')] + [(f, 'f8') for f in FORCES] + [('gap', 'f8')])
            tf_data[label] = np.array(rows, dtype=dt)

    if len(tf_data) < 3:
        print("Donnees insuffisantes pour planche Scalp")
        return None

    fig = plt.figure(figsize=(21, 7), facecolor='#1a1a2e')
    gs = fig.add_gridspec(2, 3, hspace=0.18, wspace=0.1, height_ratios=[1.5, 1])

    for col_idx, (label, arr) in enumerate(tf_data.items()):
        t = [datetime.fromtimestamp(int(x), tz=timezone.utc) for x in arr['t']]
        close = arr['close']
        high = arr['high']
        low = arr['low']
        gbp = arr['f_gbp']
        usd = arr['f_usd']
        eur = arr['f_eur']
        gap = arr['gap']

        dgbp = np.diff(gbp, prepend=gbp[0])
        dusd = np.diff(usd, prepend=usd[0])

        congestion = (dgbp * dusd) > 0

        p75_gbp = np.percentile(np.abs(dgbp), 75)
        p75_usd = np.percentile(np.abs(dusd), 75)
        strong_dgap = ((dgbp * dusd) < 0) & (np.abs(dgbp) > p75_gbp) & (np.abs(dusd) > p75_usd)

        # Top: Prix avec High/Low
        ax_price = fig.add_subplot(gs[0, col_idx])
        ax_price.plot(t, close, color='#ffaa00', linewidth=0.8)
        ax_price.plot(t, high, color='#555555', linewidth=0.4, alpha=0.6, label='High')
        ax_price.plot(t, low, color='#555555', linewidth=0.4, alpha=0.6, label='Low')
        ax_price.fill_between(t, low, high, color='#555555', alpha=0.05)
        ax_price.set_facecolor('#16213e')
        ax_price.tick_params(colors='#e0e0e0', labelsize=7)
        for spine in ax_price.spines.values():
            spine.set_color('#3d4a6b')
        ax_price.grid(True, alpha=0.15, color='#3d4a6b')
        ax_price.set_ylabel(f'{label} Close', color='#e0e0e0', fontsize=8)
        ax_price.xaxis.set_tick_params(rotation=30)

        # Bottom: Forces SDI
        ax_force = fig.add_subplot(gs[1, col_idx], sharex=ax_price)

        for i, c in enumerate(congestion):
            if c and i < len(t) - 1:
                ax_force.axvspan(t[i], t[i+1], alpha=0.08, color='gray')

        for i, d in enumerate(strong_dgap):
            if d:
                ax_force.plot(t[i], gbp[i], 'v', color='#ff4444', markersize=4, alpha=0.8)

        ax_force.plot(t, gbp, color='#FF8C00', linewidth=2.0, label='GBP')
        ax_force.plot(t, usd, color='#00FFFF', linewidth=2.0, label='USD')
        ax_force.plot(t, eur, color='#7CFC00', linewidth=1.4, linestyle='--', alpha=0.85, label='EUR')

        ax_force.axhline(y=30, color='#555555', linewidth=0.6, linestyle=':')
        ax_force.axhline(y=50, color='#555555', linewidth=0.4, linestyle='-')
        ax_force.axhline(y=70, color='#555555', linewidth=0.6, linestyle=':')

        ax_force.set_facecolor('#16213e')
        ax_force.tick_params(colors='#e0e0e0', labelsize=7)
        for spine in ax_force.spines.values():
            spine.set_color('#3d4a6b')
        ax_force.grid(True, alpha=0.15, color='#3d4a6b')
        ax_force.set_ylabel(f'{label} Forces', color='#e0e0e0', fontsize=8)
        ax_force.set_ylim(0, 100)
        ax_force.legend(loc='upper left', fontsize=6, facecolor='#16213e', edgecolor='#3d4a6b', labelcolor='#e0e0e0', ncol=3)

        last_state = compute_tf_state(arr)
        if last_state:
            title = f"{label} | Close {last_state['close']:.5f} | GBP {last_state['gbp']:.1f} vs USD {last_state['usd']:.1f} | G-U {last_state['gu']:+.1f} Panier {last_state['panier']:.1f}"
            ax_price.set_title(title, color='#e0e0e0', fontsize=9, pad=4)

    plt.suptitle('V10 SDI TCSWL 600+ Microscope Scalp (M15/M5/M1) — IDENTITE TF STRICTE',
                 color='#e0e0e0', fontsize=12, y=0.98)

    png_path = EXPORT_DIR / "replay_gbpusd_scalp_latest.png"
    plt.savefig(png_path, dpi=150, facecolor='#1a1a2e', bbox_inches='tight')
    plt.close()
    return png_path

def get_key_levels(conn):
    """Extrait les niveaux clés GBP/USD depuis v10_closed.db."""
    cur = conn.cursor()
    levels = {}

    # Prev W1 High/Low (semaine précédente = avant-dernière bougie W1)
    cur.execute("""
        SELECT high, low FROM closed_w1
        WHERE symbol = ? AND bar_time <= ?
        ORDER BY bar_time DESC LIMIT 2
    """, (SYMBOL, int(datetime.now(timezone.utc).timestamp())))
    w1_rows = cur.fetchall()
    if len(w1_rows) >= 2:
        levels['prev_w1_high'] = w1_rows[1][0]
        levels['prev_w1_low'] = w1_rows[1][1]
    if len(w1_rows) >= 1:
        levels['curr_w1_high'] = w1_rows[0][0]
        levels['curr_w1_low'] = w1_rows[0][1]

    # Prev D1 High/Low (jour précédent)
    cur.execute("""
        SELECT high, low FROM closed_d1
        WHERE symbol = ? AND bar_time <= ?
        ORDER BY bar_time DESC LIMIT 2
    """, (SYMBOL, int(datetime.now(timezone.utc).timestamp())))
    d1_rows = cur.fetchall()
    if len(d1_rows) >= 2:
        levels['prev_d1_high'] = d1_rows[1][0]
        levels['prev_d1_low'] = d1_rows[1][1]

    # H4 5D High/Low (dernières ~30 barres H4 = 5 jours)
    cur.execute("""
        SELECT MAX(high), MIN(low) FROM (
            SELECT high, low FROM closed_h4
            WHERE symbol = ? AND bar_time <= ?
            ORDER BY bar_time DESC LIMIT 30
        )
    """, (SYMBOL, int(datetime.now(timezone.utc).timestamp())))
    h4_5d = cur.fetchone()
    if h4_5d:
        levels['h4_5d_high'] = h4_5d[0]
        levels['h4_5d_low'] = h4_5d[1]

    # Today H1 High/Low (session du jour - barres H1 depuis 00:00 UTC)
    today_start = int(datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    cur.execute("""
        SELECT MAX(high), MIN(low) FROM closed_h1
        WHERE symbol = ? AND bar_time >= ? AND bar_time <= ?
    """, (SYMBOL, today_start, int(datetime.now(timezone.utc).timestamp())))
    h1_today = cur.fetchone()
    if h1_today:
        levels['today_h1_high'] = h1_today[0]
        levels['today_h1_low'] = h1_today[1]

    # Today M15 High/Low (session du jour)
    cur.execute("""
        SELECT MAX(high), MIN(low) FROM closed_m15
        WHERE symbol = ? AND bar_time >= ? AND bar_time <= ?
    """, (SYMBOL, today_start, int(datetime.now(timezone.utc).timestamp())))
    m15_today = cur.fetchone()
    if m15_today:
        levels['today_m15_high'] = m15_today[0]
        levels['today_m15_low'] = m15_today[1]

    return levels

def compute_distances_to_levels(current_close, levels):
    """Calcule les distances en pips vers les 2 niveaux les plus proches (au-dessus et en-dessous)."""
    level_values = []
    for k, v in levels.items():
        if v is not None:
            level_values.append((k, v))

    above = [(k, v) for k, v in level_values if v > current_close]
    below = [(k, v) for k, v in level_values if v < current_close]

    above_sorted = sorted(above, key=lambda x: x[1])
    below_sorted = sorted(below, key=lambda x: x[1], reverse=True)

    nearest_above = above_sorted[0] if above_sorted else None
    nearest_below = below_sorted[0] if below_sorted else None

    pip = 0.0001
    result = {}
    if nearest_above:
        result['nearest_above'] = (nearest_above[0], nearest_above[1], int((nearest_above[1] - current_close) / pip))
    if nearest_below:
        result['nearest_below'] = (nearest_below[0], nearest_below[1], int((current_close - nearest_below[1]) / pip))

    return result

def generate_comprehensive_summary(conn, tf_states_all, levels, distances, audit_results, repaint_results, gap_results, var_results):
    """Génère la mini-fiche texte complète 8-TF + Niveaux Clés."""
    summary_path = EXPORT_DIR / "audit_sdi_summary.txt"
    now_str = datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S')

    with open(summary_path, 'w') as f:
        f.write("=== V10 SDI TCSWL 600+ MINI-FICHE 8-TF + NIVEAUX CLES ===\n")
        f.write(f"Generated: {now_str} UTC\n")
        f.write("=" * 95 + "\n")

        # Tableau 8-TF
        f.write(f"{'TF':<4} {'Time(UTC)':<16} {'Close':>9} {'GBP':>6} {'USD':>6} {'G-U':>6} {'Panier':>6} {'dGBP':>6} {'dUSD':>6} {'EUR-GBP':>7} {'State':<6}\n")
        f.write("-" * 95 + "\n")
        tf_order = ['W1', 'D1', 'H4', 'H1', 'M30', 'M15', 'M5', 'M1']
        for label in tf_order:
            s = tf_states_all.get(label)
            if s:
                f.write(f"{label:<4} {s['time']:<16} {s['close']:>9.5f} {s['gbp']:>6.1f} {s['usd']:>6.1f} {s['gu']:>+6.1f} {s['panier']:>6.1f} {s['dgbp']:>+6.2f} {s['dusd']:>+6.2f} {s['eur_gbp']:>+7.2f} {s['state']:<6}\n")
            else:
                f.write(f"{label:<4} {'N/A':<16} {'N/A':>9} {'N/A':>6} {'N/A':>6} {'N/A':>6} {'N/A':>6} {'N/A':>6} {'N/A':>6} {'N/A':>7} {'N/A':<6}\n")
        f.write("-" * 95 + "\n\n")

        # NIVEAUX CLES GBP/USD (max 6 lignes)
        f.write("NIVEAUX CLES GBP/USD\n")
        f.write("-" * 95 + "\n")

        if 'prev_w1_high' in levels:
            f.write(f"Prev W1 High / Low      : {levels['prev_w1_high']:.5f} / {levels['prev_w1_low']:.5f}\n")
        if 'curr_w1_high' in levels:
            f.write(f"Curr W1 High / Low      : {levels['curr_w1_high']:.5f} / {levels['curr_w1_low']:.5f}\n")
        if 'prev_d1_high' in levels:
            f.write(f"Prev D1 High / Low      : {levels['prev_d1_high']:.5f} / {levels['prev_d1_low']:.5f}\n")
        if 'h4_5d_high' in levels:
            f.write(f"H4 5D High / Low        : {levels['h4_5d_high']:.5f} / {levels['h4_5d_low']:.5f}\n")
        if 'today_h1_high' in levels:
            f.write(f"Today H1 High / Low     : {levels['today_h1_high']:.5f} / {levels['today_h1_low']:.5f}\n")
        if 'today_m15_high' in levels:
            f.write(f"Today M15 High / Low    : {levels['today_m15_high']:.5f} / {levels['today_m15_low']:.5f}\n")

        f.write("\n")
        f.write("DISTANCES CLOSE ACTUEL -> NIVEAUX PROCHES (pips)\n")
        f.write("-" * 95 + "\n")
        if 'nearest_above' in distances:
            name, val, pips = distances['nearest_above']
            f.write(f"Au-dessus  : {name} = {val:.5f}  (+{pips} pips)\n")
        if 'nearest_below' in distances:
            name, val, pips = distances['nearest_below']
            f.write(f"En-dessous : {name} = {val:.5f}  (-{pips} pips)\n")

        f.write("\n" + "=" * 95 + "\n")
        f.write(f"V10 SDI TCSWL 600+ Audit Summary - {now_str} UTC\n")
        f.write("=" * 95 + "\n\n")

        f.write("1) BOITE NOIRE (sommes forces, quantiles, re-scaling)\n")
        for tf in TF_TARGETS:
            r = audit_results[tf]
            f.write(f"  {tf}: n={r['n_candles']} sum in [{r['sum_min']:.1f},{r['sum_max']:.1f}] mu={r['sum_mean']:.2f} sigma={r['sum_std']:.2f}\n")
            f.write(f"    f_gbp: q05={r['f_gbp_q05']:.1f} q50={r['f_gbp_q50']:.1f} q95={r['f_gbp_q95']:.1f} eq0={r['f_gbp_eq_0']} eq100={r['f_gbp_eq_100']}\n")
            f.write(f"    f_usd: q05={r['f_usd_q05']:.1f} q50={r['f_usd_q50']:.1f} q95={r['f_usd_q95']:.1f} eq0={r['f_usd_eq_0']} eq100={r['f_usd_eq_100']}\n")
            f.write(f"    gbp-usd: q05={r['gbp_usd_q05']:.1f} q50={r['gbp_usd_q50']:.1f} q95={r['gbp_usd_q95']:.1f}\n")
        f.write("\n2) ANTI-REPAINT (backup vs live)\n")
        for tf in TF_TARGETS:
            r = repaint_results[tf]
            f.write(f"  {tf}: {r['status']} max_diff={r['max_diff']:.2e} mean_diff={r['mean_diff']:.2e} mismatches={r.get('mismatch_count',0)}\n")
        f.write("\n3) FORMING-CLOSED GAP (moy |delta| sur bar_time communs)\n")
        for tf in TF_TARGETS:
            r = gap_results[tf]
            if r['status'] == 'ok':
                f.write(f"  {tf}: mean={r['mean_abs_gap']:.2e} max={r['max_abs_gap']:.2e}\n")
            else:
                f.write(f"  {tf}: {r['status']}\n")
        f.write("\n4) BIAIS VARIANCE (std diff, corr GBP vs autres, corr dGBP-USD vs dClose)\n")
        for tf in TF_TARGETS:
            r = var_results[tf]
            if r:
                f.write(f"  {tf}: sigma(NZD)={r.get('std_diff_f_nzd',0):.4f} sigma(AUD)={r.get('std_diff_f_aud',0):.4f} sigma(EUR)={r.get('std_diff_f_eur',0):.4f}\n")
                f.write(f"    corr(GBP,USD)={r.get('corr_gbp_f_usd',0):.3f} corr(GBP,EUR)={r.get('corr_gbp_f_eur',0):.3f} corr(GBP,JPY)={r.get('corr_gbp_f_jpy',0):.3f}\n")
                f.write(f"    corr(dGBP-USD, dClose_t)={r.get('corr_dgbpusd_close_t',0):.3f} corr(dGBP-USD, dClose_t+1)={r.get('corr_dgbpusd_close_t1',0):.3f}\n")
        f.write("\n5) DERNIERES 20 BOUGIES CLOSED_M15\n")
        table20 = load_last_20_m15(conn)
        f.write("Heure | Close | GBP | USD | Gap | dGBP | dUSD | Rang_GBP | Etat\n")
        f.write("-" * 70 + "\n")
        for row in table20:
            f.write(f"{row[0]} | {row[1]:.5f} | {row[2]:.1f} | {row[3]:.1f} | {row[4]:.1f} | {row[5]:.2f} | {row[6]:.2f} | {row[7]}/8 | {row[8]}\n")

    return summary_path

def generate_replay_plot(conn):
    """Ancien plot M5/M15 conserve pour compatibilite."""
    for tf in ['closed_m5', 'closed_m15']:
        arr = load_tf(conn, tf, hours=10)
        if arr is None:
            continue
    cur = conn.cursor()
    cur.execute("""
        SELECT bar_time, close, f_gbp, f_usd, f_eur, fatman_gap
        FROM closed_m5 WHERE symbol = ?
        ORDER BY bar_time DESC LIMIT 120
    """, (SYMBOL,))
    m5_rows = cur.fetchall()[::-1]
    cur.execute("""
        SELECT bar_time, close, f_gbp, f_usd, f_eur, fatman_gap
        FROM closed_m15 WHERE symbol = ?
        ORDER BY bar_time DESC LIMIT 40
    """, (SYMBOL,))
    m15_rows = cur.fetchall()[::-1]
    if not m5_rows or not m15_rows:
        return None
    fig, axes = plt.subplots(4, 1, figsize=(14, 10), sharex='col', gridspec_kw={'height_ratios': [2, 1, 2, 1]})
    fig.patch.set_facecolor('#1a1a2e')
    for ax in axes:
        ax.set_facecolor('#16213e')
        ax.tick_params(colors='#e0e0e0')
        for spine in ax.spines.values():
            spine.set_color('#3d4a6b')
    m5_t = [datetime.fromtimestamp(r[0], tz=timezone.utc) for r in m5_rows]
    m5_close = [r[1] for r in m5_rows]
    m5_gbp = [r[2] for r in m5_rows]
    m5_usd = [r[3] for r in m5_rows]
    m5_eur = [r[4] for r in m5_rows]
    m5_gap = [r[5] for r in m5_rows]
    m15_t = [datetime.fromtimestamp(r[0], tz=timezone.utc) for r in m15_rows]
    m15_close = [r[1] for r in m15_rows]
    m15_gbp = [r[2] for r in m15_rows]
    m15_usd = [r[3] for r in m15_rows]
    m15_eur = [r[4] for r in m15_rows]
    m15_gap = [r[5] for r in m15_rows]
    axes[0].plot(m5_t, m5_close, color='#ffaa00', linewidth=0.8, label='Close')
    axes[0].set_ylabel('M5 Price', color='#e0e0e0', fontsize=9)
    axes[0].legend(loc='upper left', fontsize=7, facecolor='#16213e', edgecolor='#3d4a6b', labelcolor='#e0e0e0')
    axes[0].grid(True, alpha=0.2, color='#3d4a6b')
    m5_dgbp = np.diff(m5_gbp, prepend=m5_gbp[0])
    m5_dusd = np.diff(m5_usd, prepend=m5_usd[0])
    congestion = (m5_dgbp * m5_dusd) > 0
    dgap = (m5_dgbp * m5_dusd) < 0
    p75_gbp = np.percentile(np.abs(m5_dgbp), 75)
    p75_usd = np.percentile(np.abs(m5_dusd), 75)
    strong_dgap = dgap & (np.abs(m5_dgbp) > p75_gbp) & (np.abs(m5_dusd) > p75_usd)
    for i, (c, d) in enumerate(zip(congestion, strong_dgap)):
        if c:
            axes[1].axvspan(m5_t[i], m5_t[min(i+1, len(m5_t)-1)], alpha=0.1, color='gray')
        if d:
            axes[1].plot(m5_t[i], m5_gbp[i], 'v', color='#ff4444', markersize=4, alpha=0.8)
    axes[1].plot(m5_t, m5_gbp, color='#FF8C00', linewidth=1.0, label='GBP')
    axes[1].plot(m5_t, m5_usd, color='#00FFFF', linewidth=1.0, label='USD')
    axes[1].plot(m5_t, m5_eur, color='#2E8B57', linewidth=0.7, linestyle=':', label='EUR')
    axes[1].set_ylabel('M5 Forces', color='#e0e0e0', fontsize=9)
    axes[1].legend(loc='upper left', fontsize=7, facecolor='#16213e', edgecolor='#3d4a6b', labelcolor='#e0e0e0')
    axes[1].grid(True, alpha=0.2, color='#3d4a6b')
    axes[1].axhline(y=0, color='#555', linewidth=0.5)
    m15_dgbp = np.diff(m15_gbp, prepend=m15_gbp[0])
    m15_dusd = np.diff(m15_usd, prepend=m15_usd[0])
    congestion15 = (m15_dgbp * m15_dusd) > 0
    dgap15 = (m15_dgbp * m15_dusd) < 0
    p75_gbp15 = np.percentile(np.abs(m15_dgbp), 75)
    p75_usd15 = np.percentile(np.abs(m15_dusd), 75)
    strong_dgap15 = dgap15 & (np.abs(m15_dgbp) > p75_gbp15) & (np.abs(m15_dusd) > p75_usd15)
    axes[2].plot(m15_t, m15_close, color='#ffaa00', linewidth=0.8, label='Close')
    axes[2].set_ylabel('M15 Price', color='#e0e0e0', fontsize=9)
    axes[2].legend(loc='upper left', fontsize=7, facecolor='#16213e', edgecolor='#3d4a6b', labelcolor='#e0e0e0')
    axes[2].grid(True, alpha=0.2, color='#3d4a6b')
    for i, (c, d) in enumerate(zip(congestion15, strong_dgap15)):
        if c:
            axes[3].axvspan(m15_t[i], m15_t[min(i+1, len(m15_t)-1)], alpha=0.1, color='gray')
        if d:
            axes[3].plot(m15_t[i], m15_gbp[i], 'v', color='#ff4444', markersize=4, alpha=0.8)
    axes[3].plot(m15_t, m15_gbp, color='#FF8C00', linewidth=1.0, label='GBP')
    axes[3].plot(m15_t, m15_usd, color='#00FFFF', linewidth=1.0, label='USD')
    axes[3].plot(m15_t, m15_eur, color='#2E8B57', linewidth=0.7, linestyle=':', label='EUR')
    axes[3].set_ylabel('M15 Forces', color='#e0e0e0', fontsize=9)
    axes[3].legend(loc='upper left', fontsize=7, facecolor='#16213e', edgecolor='#3d4a6b', labelcolor='#e0e0e0')
    axes[3].grid(True, alpha=0.2, color='#3d4a6b')
    axes[3].axhline(y=0, color='#555', linewidth=0.5)
    plt.tight_layout()
    ts = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
    png_path = EXPORT_DIR / f"replay_gbpusd_m5_m15_{ts}.png"
    plt.savefig(png_path, dpi=180, facecolor='#1a1a2e')
    plt.close()
    return png_path

def main():
    parser = argparse.ArgumentParser(description='V10 SDI TCSWL 600+ Audit & Replay Generator')
    parser.add_argument('--mode', choices=['all', 'htf', 'intraday', 'scalp'], default='all',
                        help='Mode de génération: all (défaut), htf, intraday, scalp')
    args = parser.parse_args()

    print("=== V10 SDI TCSWL 600+ Audit & Replay ===")
    conn = connect_ro(DB_PATH)
    backup_path = find_latest_backup()
    conn_backup = connect_ro(backup_path) if backup_path else None
    if backup_path:
        print(f"Backup trouve: {backup_path}")
    else:
        print("Aucun backup trouve - test anti-repaint ignore")
    print(f"DB principale: {DB_PATH}")

    audit_results = {}
    repaint_results = {}
    gap_results = {}
    var_results = {}
    for tf in TF_TARGETS:
        print(f"--- {tf} ---")
        audit_results[tf] = audit_boite_noire(conn, tf)
        print(f"  Bougies: {audit_results[tf]['n_candles']}")
        print(f"  Sum forces: min={audit_results[tf]['sum_min']:.2f} max={audit_results[tf]['sum_max']:.2f} mean={audit_results[tf]['sum_mean']:.2f} std={audit_results[tf]['sum_std']:.2f}")
        repaint_results[tf] = anti_repaint_check(conn, conn_backup, tf)
        print(f"  Anti-repaint: {repaint_results[tf]['status']} (max_diff={repaint_results[tf]['max_diff']:.2e})")
        gap_results[tf] = forming_closed_gap(conn, tf)
        if gap_results[tf]['status'] == 'ok':
            print(f"  Forming-Closed gap: mean={gap_results[tf]['mean_abs_gap']:.2e} max={gap_results[tf]['max_abs_gap']:.2e}")
        else:
            print(f"  Forming-Closed gap: {gap_results[tf]['status']}")
        var_results[tf] = variance_bias(conn, tf)
        if var_results[tf]:
            print(f"  Std diff f_nzd: {var_results[tf].get('std_diff_f_nzd', 0):.4f} f_aud: {var_results[tf].get('std_diff_f_aud', 0):.4f} f_eur: {var_results[tf].get('std_diff_f_eur', 0):.4f}")
            print(f"  Corr GBP-USD vs close(t): {var_results[tf].get('corr_dgbpusd_close_t', 0):.4f} vs close(t+1): {var_results[tf].get('corr_dgbpusd_close_t1', 0):.4f}")

    png_sizes = {}

    # Charger tous les états TF pour la summary complète
    tf_states_all = {}
    # HTF
    for tf_name, n_bars, label in TF_HTF_CONFIG:
        cur = conn.cursor()
        cols = ','.join(['bar_time', 'close'] + FORCES + ['fatman_gap'])
        cur.execute(f"""
            SELECT {cols} FROM {tf_name}
            WHERE symbol = ? AND bar_time <= ?
            ORDER BY bar_time DESC LIMIT ?
        """, (SYMBOL, int(datetime.now(timezone.utc).timestamp()), n_bars))
        rows = cur.fetchall()[::-1]
        if rows:
            dt = np.dtype([('t', 'i8'), ('close', 'f8')] + [(f, 'f8') for f in FORCES] + [('gap', 'f8')])
            arr = np.array(rows, dtype=dt)
            s = compute_tf_state(arr)
            if s:
                tf_states_all[label] = s
    # Intraday 4-TF
    for tf_name, hours, label in TF_REPLAY_CONFIG:
        arr = load_tf_for_replay(conn, tf_name, hours)
        if arr is not None:
            s = compute_tf_state(arr)
            if s:
                tf_states_all[label] = s
    # Scalp LTF
    for tf_name, n_bars, label in TF_SCALP_CONFIG:
        cur = conn.cursor()
        cols = ','.join(['bar_time', 'close'] + FORCES + ['fatman_gap'])
        cur.execute(f"""
            SELECT {cols} FROM {tf_name}
            WHERE symbol = ? AND bar_time <= ?
            ORDER BY bar_time DESC LIMIT ?
        """, (SYMBOL, int(datetime.now(timezone.utc).timestamp()), n_bars))
        rows = cur.fetchall()[::-1]
        if rows:
            dt = np.dtype([('t', 'i8'), ('close', 'f8')] + [(f, 'f8') for f in FORCES] + [('gap', 'f8')])
            arr = np.array(rows, dtype=dt)
            s = compute_tf_state(arr)
            if s:
                tf_states_all[label] = s

    # Génération selon le mode
    if args.mode in ('all', 'htf'):
        png_path_htf = generate_htf_replay_plot(conn)
        if png_path_htf:
            size_kb = png_path_htf.stat().st_size / 1024
            png_sizes['HTF'] = size_kb
            print(f"Replay HTF PNG: {png_path_htf} ({size_kb:.1f} KB)")

    if args.mode in ('all', 'intraday'):
        png_path_4tf = generate_4tf_replay_plot(conn)
        if png_path_4tf:
            size_kb = png_path_4tf.stat().st_size / 1024
            png_sizes['Intraday'] = size_kb
            print(f"Replay 4-TF PNG: {png_path_4tf} ({size_kb:.1f} KB)")

    if args.mode in ('all', 'scalp'):
        png_path_scalp = generate_scalp_replay_plot(conn)
        if png_path_scalp:
            size_kb = png_path_scalp.stat().st_size / 1024
            png_sizes['Scalp'] = size_kb
            print(f"Replay Scalp PNG: {png_path_scalp} ({size_kb:.1f} KB)")

    # Toujours générer l'ancien plot pour compat
    png_path = generate_replay_plot(conn)
    print(f"Replay PNG (legacy): {png_path}")

    # Niveaux clés et distances
    levels = get_key_levels(conn)
    current_close = tf_states_all.get('M1', {}).get('close', 0)
    if current_close == 0:
        current_close = tf_states_all.get('M5', {}).get('close', 0)
    if current_close == 0:
        current_close = tf_states_all.get('M15', {}).get('close', 0)
    distances = compute_distances_to_levels(current_close, levels)

    # Summary complète
    summary_path = generate_comprehensive_summary(conn, tf_states_all, levels, distances,
                                                   audit_results, repaint_results, gap_results, var_results)
    print(f"Summary: {summary_path}")

    # Affichage console compact
    print("\n=== MINI-FICHE 8-TF + NIVEAUX CLES (console) ===")
    print(f"{'TF':<4} {'Time(UTC)':<16} {'Close':>9} {'GBP':>6} {'USD':>6} {'G-U':>6} {'Panier':>6} {'dGBP':>6} {'dUSD':>6} {'EUR-GBP':>7} {'State':<6}")
    print("-" * 95)
    for label in ['W1', 'D1', 'H4', 'H1', 'M30', 'M15', 'M5', 'M1']:
        s = tf_states_all.get(label)
        if s:
            print(f"{label:<4} {s['time']:<16} {s['close']:>9.5f} {s['gbp']:>6.1f} {s['usd']:>6.1f} {s['gu']:>+6.1f} {s['panier']:>6.1f} {s['dgbp']:>+6.2f} {s['dusd']:>+6.2f} {s['eur_gbp']:>+7.2f} {s['state']:<6}")
        else:
            print(f"{label:<4} {'N/A':<16} {'N/A':>9} {'N/A':>6} {'N/A':>6} {'N/A':>6} {'N/A':>6} {'N/A':>6} {'N/A':>7} {'N/A':<6}")
    print("-" * 95)

    print("\nNIVEAUX CLES GBP/USD")
    if 'prev_w1_high' in levels:
        print(f"Prev W1 High / Low      : {levels['prev_w1_high']:.5f} / {levels['prev_w1_low']:.5f}")
    if 'curr_w1_high' in levels:
        print(f"Curr W1 High / Low      : {levels['curr_w1_high']:.5f} / {levels['curr_w1_low']:.5f}")
    if 'prev_d1_high' in levels:
        print(f"Prev D1 High / Low      : {levels['prev_d1_high']:.5f} / {levels['prev_d1_low']:.5f}")
    if 'h4_5d_high' in levels:
        print(f"H4 5D High / Low        : {levels['h4_5d_high']:.5f} / {levels['h4_5d_low']:.5f}")
    if 'today_h1_high' in levels:
        print(f"Today H1 High / Low     : {levels['today_h1_high']:.5f} / {levels['today_h1_low']:.5f}")
    if 'today_m15_high' in levels:
        print(f"Today M15 High / Low    : {levels['today_m15_high']:.5f} / {levels['today_m15_low']:.5f}")

    print("\nDISTANCES CLOSE ACTUEL -> NIVEAUX PROCHES (pips)")
    if 'nearest_above' in distances:
        name, val, pips = distances['nearest_above']
        print(f"Au-dessus  : {name} = {val:.5f}  (+{pips} pips)")
    if 'nearest_below' in distances:
        name, val, pips = distances['nearest_below']
        print(f"En-dessous : {name} = {val:.5f}  (-{pips} pips)")

    if conn_backup:
        conn_backup.close()
    conn.close()

    # Retourner les tailles PNG pour le rapport
    return png_sizes

if __name__ == '__main__':
    main()
