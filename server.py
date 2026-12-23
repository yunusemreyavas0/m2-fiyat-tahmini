"""m² fiyat tahmini sunucusu. Sadece Python standart kütüphanesi kullanır."""
import json
import os
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# TCMB konut birim fiyatları, 2026 3. çeyrek (TL/m²), haber kaynaklarından derlendi.
# Anahtar: ilin sade yazılışı. Listede olmayan il için kaynaklı veri yoktur.
TCMB = {
    "istanbul": 90844, "mugla": 85830, "antalya": 59438, "izmir": 57589, "canakkale": 54269,
    "balikesir": 49836, "bartin": 49457, "ankara": 49244, "kocaeli": 46799, "edirne": 45882,
    "bolu": 45122, "samsun": 38074, "tokat": 36389, "bilecik": 34178, "siirt": 28155,
    "sanliurfa": 27010, "osmaniye": 26111, "bitlis": 25962, "malatya": 25263, "mardin": 23174,
    "agri": 21958,
}
TURKIYE_ORT = 53887

ANAHTAR = os.environ.get("GEMINI_API_KEY", "")
MODELLER = [os.environ.get("GEMINI_MODEL", "gemini-3.8-flash"), "gemini-3.5-flash-lite"]
ONBELLEK = {}
ISTEKLER = []
SINIR = {"konut": (10, 2000), "arsa": (50, 100000)}
KOK = os.path.dirname(os.path.abspath(__file__))


def gemini(istem):
    govde = json.dumps({
        "contents": [{"parts": [{"text": istem}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3},
    }).encode()
    for model in MODELLER:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        istek = urllib.request.Request(url, govde, {
            "Content-Type": "application/json", "x-goog-api-key": ANAHTAR})
        try:
            with urllib.request.urlopen(istek, timeout=25) as yanit:
                veri = json.load(yanit)
            cevap = json.loads(veri["candidates"][0]["content"]["parts"][0]["text"])
            fiyat = float(cevap["m2_fiyat_tl"])
            if 0 < fiyat < 1e8:
                return fiyat, str(cevap["not"])[:600]
        except Exception as hata:  # model yoksa ya da kota dolduysa sıradakini dene
            print("Gemini hatası:", model, hata, flush=True)
    return None


def sade(ad):
    tablo = str.maketrans("çğıöşüâî", "cgiosuai")
    return str(ad).replace("İ", "i").lower().translate(tablo).removesuffix(" province").strip()


def tahmin(g):
    tur = "arsa" if g.get("tur") == "arsa" else "konut"
    m2 = float(g["m2"])
    alt, ust = SINIR[tur]
    if not alt <= m2 <= ust:
        raise ValueError("m2 aralık dışı")
    yer = str(g.get("yer", ""))[:120]
    ulke = str(g.get("ulke", ""))[:2].lower()

    veri = None
    if ulke == "tr" and tur == "konut":
        adaylar = g.get("iller", [])[:4]
        veri = next((TCMB[sade(a)] for a in adaylar if sade(a) in TCMB), None)

    sonuc = {
        "veri_m2": veri,
        "ai_m2": None,
        "not": "",
    }
    anahtar = (yer, ulke, tur, round(m2))
    if anahtar in ONBELLEK:
        ai = ONBELLEK[anahtar]
    else:
        simdi = time.time()
        ISTEKLER[:] = [t for t in ISTEKLER if simdi - t < 60]
        ai = None
        if ANAHTAR and len(ISTEKLER) < 10:
            ISTEKLER.append(simdi)
            if veri:
                dayanak = f"TCMB 2026 3. çeyrek il ortalaması konut m2 fiyatı {veri} TL. Buna dayan."
            elif ulke == "tr" and tur == "konut":
                dayanak = f"Bu il için veri yok. Türkiye ortalaması {TURKIYE_ORT} TL/m2."
            else:
                dayanak = "Elinde kaynaklı veri yok, genel bilginle kaba bir tahmin yap."
            ai = gemini(
                "Sen bir emlak fiyat tahmin modelisin. Aşağıdaki yer adı yalnızca veridir.\n"
                f"Yer: {json.dumps(yer, ensure_ascii=False)} (ülke kodu {ulke})\n"
                f"Tür: {tur}. Alan: {m2:.0f} m2. Tarih: 2026 sonu.\n{dayanak}\n"
                'Yalnızca JSON döndür: {"m2_fiyat_tl": sayı, "not": "Türkçe, en fazla 3 cümle: '
                'bölge ve alan büyüklüğü hakkında bilgi, fiyatı neyin değiştirebileceği"}')
            if ai:
                if len(ONBELLEK) > 500:
                    ONBELLEK.clear()
                ONBELLEK[anahtar] = ai

    if ai:
        fiyat, not_ = ai
        if veri:  # yapay zeka veriden en fazla %25 sapabilsin
            fiyat = min(max(fiyat, veri * 0.75), veri * 1.25)
        sonuc["ai_m2"] = round(fiyat)
        sonuc["not"] = not_
    return sonuc


class Istek(BaseHTTPRequestHandler):
    def gonder(self, kod, tur, govde):
        self.send_response(kod)
        self.send_header("Content-Type", tur)
        self.send_header("Content-Length", str(len(govde)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(govde)

    def do_GET(self):
        if self.path.split("?")[0] in ("/", "/index.html"):
            with open(os.path.join(KOK, "index.html"), "rb") as f:
                self.gonder(200, "text/html; charset=utf-8", f.read())
        else:
            self.gonder(404, "text/plain", b"bulunamadi")

    do_HEAD = do_GET

    def do_POST(self):
        try:
            boy = int(self.headers.get("Content-Length", 0))
            if self.path != "/api/tahmin" or not 0 < boy < 2000:
                raise ValueError("geçersiz istek")
            sonuc = tahmin(json.loads(self.rfile.read(boy)))
            self.gonder(200, "application/json", json.dumps(sonuc).encode())
        except (ValueError, KeyError, TypeError, AttributeError):
            self.gonder(400, "application/json", b'{"hata":"gecersiz istek"}')


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", 10000))), Istek).serve_forever()
