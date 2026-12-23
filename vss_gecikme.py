"""VSS gecikme ölçümü: tek dosya, iki komut.

Proposal kriteri: "end-to-end latency below 100 ms, from trigger pull to registered input".

1) Saat eşitleme (oyun KAPALIYKEN, tabanca açıkken):
       python3 vss_gecikme.py sync --gun-ip 172.20.10.5 --pings 30
   Tabancaya PING yollar, PONG ile saat farkını ölçer, gecikme_saat.json yazar.

2) Oyun oturumunu oyna (oyun normal açılır, sessions/ klasörüne CSV yazılır).

3) Hesapla:
       python3 vss_gecikme.py report
   Varsayılan olarak en yeni sessions/session_*.csv dosyasını ve gecikme_saat.json'u kullanır.
   Çıktıyı gecikme_sonuc.txt olarak da yazar.

Hesap:
   tek yön gecikme = (Pi'nin atışı aldığı an) - (tetiğin basıldığı an, Pi saatine çevrilmiş)
   toplam gecikme   = tek yön gecikme + Pi işleme süresi (isabet kararına kadar)
   Ölçüm hata payı = en kısa PING/PONG turunun yarısı.
"""
import argparse
import json
import socket
import sys
import time
from pathlib import Path
from statistics import mean

LIMIT_MS = 100.0           # proposal 7.2: end-to-end latency below 100 ms
PING_PORT = 5006           # firmware listens here (PING_PORT); the Pi receives PONG here
OFFSET_FILE = Path("gecikme_saat.json")
RESULT_FILE = Path("gecikme_sonuc.txt")
SESSIONS = Path("sessions")


# ---------- 1) saat eşitleme ----------
def estimate_offset(exchanges):
    """exchanges: (t1, t4, esp_ms). K = esp_saniye - pi_saniye. En kısa tur kullanılır."""
    if not exchanges:
        raise SystemExit("PONG gelmedi. IP'yi, firmware'deki PING yanıtını ve Wi-Fi'yi kontrol et.")
    t1, t4, esp_ms = min(exchanges, key=lambda e: e[1] - e[0])
    return {
        "K": esp_ms / 1000.0 - (t1 + t4) / 2.0,
        "rtt_ms_min": (t4 - t1) * 1000.0,
        "rtt_ms_mean": mean((e[1] - e[0]) * 1000.0 for e in exchanges),
        "exchanges": len(exchanges),
        "measured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def cmd_sync(args):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", PING_PORT))
    sock.settimeout(0.5)
    exchanges = []
    for i in range(args.pings):
        t1 = time.monotonic()
        sock.sendto(f"PING,{i}".encode(), (args.gun_ip, PING_PORT))
        try:
            data, _ = sock.recvfrom(128)
        except socket.timeout:
            continue
        t4 = time.monotonic()
        parts = data.decode(errors="ignore").strip().split(",")
        if len(parts) == 3 and parts[0] == "PONG":
            exchanges.append((t1, t4, int(parts[2])))
        time.sleep(0.05)
    sock.close()
    result = estimate_offset(exchanges)
    result["gun_ip"] = args.gun_ip
    OFFSET_FILE.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"PONG: {result['exchanges']} / {args.pings}")
    print(f"tur gecikmesi (en kısa): {result['rtt_ms_min']:.1f} ms, ortalama {result['rtt_ms_mean']:.1f} ms")
    print(f"saat farkı hata payı: ±{result['rtt_ms_min'] / 2:.1f} ms")
    print(f"kaydedildi: {OFFSET_FILE.resolve()}")


# ---------- 2) hesap ----------
def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _pct(values, p):
    ordered = sorted(values)
    return ordered[max(0, min(len(ordered) - 1, round(p / 100 * len(ordered)) - 1))]


def cmd_report(args):
    import csv
    csv_path = Path(args.csv) if args.csv else max(SESSIONS.glob("session_*.csv"), key=lambda p: p.stat().st_mtime)
    if not OFFSET_FILE.exists():
        raise SystemExit("gecikme_saat.json yok. Önce: python3 vss_gecikme.py sync --gun-ip <IP>")
    off = json.loads(OFFSET_FILE.read_text(encoding="utf-8"))
    K = off["K"]
    with open(csv_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    one_way, proc, total, hits = [], [], [], 0
    judged = 0
    for r in rows:
        if r.get("hit") in ("True", "False"):
            judged += 1
            hits += r["hit"] == "True"
        esp, t_trig, pr = _num(r.get("esp_millis")), _num(r.get("t_trigger")), _num(r.get("process_ms"))
        if esp is None or t_trig is None or pr is None:
            continue
        press_pi = esp / 1000.0 - K                 # tetik anı, Pi saatinde
        ow = (t_trig - press_pi) * 1000.0           # tek yön gecikme
        one_way.append(ow)
        proc.append(pr)
        total.append(ow + pr)

    out = []
    out.append(f"Oturum: {csv_path}")
    out.append(f"Atış satırı: {len(rows)}, isabet/ıska değerlendirilen: {judged}, isabet: {hits}")
    out.append(f"Saat eşitleme: {off.get('measured_at', '?')}, hata payı ±{off['rtt_ms_min'] / 2:.1f} ms")
    out.append("")
    if not total:
        out.append("Gecikme hesaplanamadı: CSV'de esp_millis / t_trigger / process_ms yok.")
    else:
        worst = max(total)
        p95 = _pct(total, 95)
        verdict = "KARŞILANDI" if p95 < LIMIT_MS else "KARŞILANMADI"
        out.append(f"Kriter: uçtan uca gecikme < {LIMIT_MS:.0f} ms (tetik basışından kayda)")
        out.append(f"Sonuç ({len(total)} atış):")
        out.append(f"  toplam   ortalama {mean(total):.1f} ms | p95 {p95:.1f} ms | en kötü {worst:.1f} ms  -> {verdict}")
        out.append(f"  tek yön  ortalama {mean(one_way):.1f} ms | en kötü {max(one_way):.1f} ms")
        out.append(f"  işleme   ortalama {mean(proc):.1f} ms | en kötü {max(proc):.1f} ms")
        out.append(f"  not: saat farkı hata payı ±{off['rtt_ms_min'] / 2:.1f} ms; tek yön değerleri buna göre okunmalı.")
    text = "\n".join(out)
    print(text)
    RESULT_FILE.write_text(text + "\n", encoding="utf-8")
    print(f"\nkaydedildi: {RESULT_FILE.resolve()}")


def main():
    ap = argparse.ArgumentParser(description="VSS gecikme ölçümü")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sync", help="tabancayla saat farkını ölç")
    s.add_argument("--gun-ip", required=True)
    s.add_argument("--pings", type=int, default=30)
    s.set_defaults(func=cmd_sync)
    r = sub.add_parser("report", help="oturum CSV'sinden gecikmeyi hesapla")
    r.add_argument("--csv", help="belirli bir CSV (yoksa en yeni oturum)")
    r.set_defaults(func=cmd_report)
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
