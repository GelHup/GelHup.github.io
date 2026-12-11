#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GelHup Tam Otomatik Haber Sistemi v3
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Mantık:
- Her kategori max 100 haber → toplam ~1000 haber
- Kategori dolunca en eski haberler arşive alınır
- Repo %80+ dolunca en eski arşiv haberleri silinir
- Groq AI ile kategori tespiti (secrets'tan)
- Sahte yorum otomatik eklenir
- Sitemap + Google/Bing ping
- Sonsuza kadar çalışır, müdahale gerektirmez
"""

import json, os, re, time, ssl, hashlib, urllib.request, urllib.parse
from datetime import datetime, timezone, timedelta
from pathlib import Path
from collections import defaultdict

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

BASE = Path(__file__).parent.parent
DATA = BASE / 'data'

# ══ SABITLER ══
KAT_MAX_HABER  = 100   # Her kategoriden max haber
TOPLAM_MAX     = 1000  # Toplam max haber (tüm kategoriler)
ARSIV_ESIGI    = 80    # Kategori %80 dolunca eski haberler arşive
REPO_MAX_MB    = 900   # Repo bu MB'ı geçince sil (GitHub 1GB limit)
SITE_URL       = "https://gelhup.github.io"

KATEGORILER = [
    "Son Dakika", "Gündem", "Siyaset", "Ekonomi", "Spor",
    "Dünya", "Magazin", "Teknoloji", "Sağlık", "Yerel",
    "Kültür-Sanat", "Yaşam"
]

def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)

def dosya_oku(yol, varsayilan=None):
    try:
        with open(yol, 'r', encoding='utf-8') as f:
            return json.load(f)
    except:
        return varsayilan or {}

def dosya_yaz(yol, data):
    Path(yol).parent.mkdir(parents=True, exist_ok=True)
    tmp = str(yol) + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, yol)

def slug_olustur(baslik):
    if not baslik: return f"haber-{int(time.time())}"
    h = {'ı':'i','İ':'i','ç':'c','Ç':'c','ş':'s','Ş':'s',
         'ğ':'g','Ğ':'g','ü':'u','Ü':'u','ö':'o','Ö':'o'}
    s = baslik.lower()
    for k, v in h.items(): s = s.replace(k, v)
    s = re.sub(r'[^a-z0-9]+', '-', s).strip('-')
    return s[:70] or f"haber-{int(time.time())}"

def html_temizle(html):
    if not html: return ''
    html = re.sub(r'<[^>]+>', ' ', html)
    html = re.sub(r'\s+', ' ', html).strip()
    return html[:1500]

# ══ KATEGORİ TESPİT ══
KELIME_KAT = {
    "Spor":        ["futbol","basketbol","galatasaray","fenerbahçe","beşiktaş","trabzonspor",
                    "süper lig","maç","gol","transfer","teknik direktör","hakem","şampiyonlar",
                    "olimpiyat","sporcu","atlet","tenisçi","yüzücü","boksör","voleybol",
                    "aek","milan","liverpool","uefa","fifa","nba","formula","atletizm","güreş"],
    "Ekonomi":     ["dolar","euro","faiz","enflasyon","merkez bankası","borsa","döviz","altın",
                    "piyasa","ihracat","ithalat","büyüme","işsizlik","ticaret","vergi","bütçe",
                    "zam","indirim","kredi","banka","asgari ücret","türk lirası","yatırım",
                    "holding","ihale","konut","inşaat","emlak","kira","ekonomi","enflasyon"],
    "Teknoloji":   ["yapay zeka","ai","iphone","android","google","microsoft","apple","tesla",
                    "uzay","roket","nasa","dijital","internet","chatgpt","robot","drone",
                    "elektrikli araç","5g","siber","yazılım","donanım","blockchain","kripto",
                    "metaverse","web3","oyun","gaming","steam","sosyal medya"],
    "Sağlık":      ["hastalık","virüs","aşı","hastane","doktor","ilaç","kanser","kalp",
                    "pandemi","ameliyat","tedavi","obezite","diyabet","alzheimer","psikoloji",
                    "sağlık bakanlığı","klinik","eczane","beslenme","rehabilitasyon","organ"],
    "Magazin":     ["şarkıcı","oyuncu","dizi","film","sinema","müzik","konser","düğün",
                    "boşanma","ilişki","ünlü","model","moda","yarışma","reality","fenomen",
                    "influencer","sanatçı","yönetmen","netflix","tiktok","instagram"],
    "Siyaset":     ["cumhurbaşkanı","başbakan","bakan","meclis","seçim","parti","chp","akp",
                    "mhp","hdp","dem parti","milletvekili","hükümet","muhalefet","anayasa",
                    "tbmm","bakanlık","belediye başkanı","erdoğan","kılıçdaroğlu","özel",
                    "yargıtay","anayasa mahkemesi","savcı","hakim","dava","tutuklama"],
    "Dünya":       ["abd","rusya","ukrayna","çin","avrupa","nato","bm","savaş","ateşkes",
                    "dışişleri","uluslararası","küresel","biden","putin","trump","xi",
                    "filistin","ortadoğu","suriye","irak","iran","almanya","fransa","İngiltere",
                    "yunanistan","ab","g20","g7","dünya bankası","imf"],
    "Yerel":       ["ilçe","mahalle","belediye","vali","kaymakam","köy","cadde","sokak",
                    "park","semt","esnaf","kentsel dönüşüm","muhtarlık"],
    "Son Dakika":  ["son dakika","acil","flaş","kritik","hayatını kaybetti","öldü","yaralandı",
                    "tutuklandı","gözaltı","istifa","deprem","sel","yangın","kaza","patlama"],
    "Kültür-Sanat":["tiyatro","sergi","müze","sanat","kültür","edebiyat","roman","kitap",
                    "resim","arkeoloji","tarihi eser","opera","bale","festival"],
    "Yaşam":       ["tarif","yemek","seyahat","turizm","tatil","eğitim","okul","üniversite",
                    "çevre","doğa","hayvan","evcil","ev","dekorasyon","diyet","yoga"],
}

def kategori_bul_kelime(baslik, ozet='', kaynak_kat=''):
    """Kelime eşleştirme ile kategori bul"""
    # Kaynak kategorisi varsa önce onu dene
    if kaynak_kat and kaynak_kat in KATEGORILER:
        return kaynak_kat
    metin = (baslik + ' ' + ozet).lower()
    puan = {}
    for kat, kelimeler in KELIME_KAT.items():
        p = sum(1 for k in kelimeler if k in metin)
        if p > 0: puan[kat] = p
    if puan: return max(puan, key=puan.get)
    return 'Gündem'

# ══ GROQ AI ══
class GroqAI:
    def __init__(self):
        self.keyler = []
        self.aktif = 0
        self.gunluk_kullanim = {}
        self.bugun = datetime.now().strftime('%Y-%m-%d')
        self._key_yukle()

    def _key_yukle(self):
        for i in ['', '_1', '_2', '_3', '_4', '_5']:
            k = os.environ.get(f'GROQ_API_KEY{i}', '').strip()
            if k and k not in self.keyler:
                self.keyler.append(k)
        log(f"Groq: {len(self.keyler)} key bulundu")

    def _aktif_key(self):
        for i in range(len(self.keyler)):
            idx = (self.aktif + i) % len(self.keyler)
            gun_key = f"{self.bugun}_{idx}"
            if self.gunluk_kullanim.get(gun_key, 0) < 13000:
                self.aktif = idx
                return self.keyler[idx]
        return None

    def kategori_bul(self, baslik, ozet=''):
        key = self._aktif_key()
        if not key: return None
        try:
            prompt = f"""Türkçe haber başlığından kategori belirle. Sadece kategori adını yaz, başka hiçbir şey yazma.
Kategoriler: {', '.join(KATEGORILER)}
Haber: "{baslik}"
Kategori:"""
            payload = {"model":"llama-3.1-8b-instant","messages":[{"role":"user","content":prompt}],"max_tokens":20,"temperature":0.1}
            req = urllib.request.Request("https://api.groq.com/openai/v1/chat/completions",
                data=json.dumps(payload).encode(),
                headers={"Authorization":f"Bearer {key}","Content-Type":"application/json"})
            with urllib.request.urlopen(req, timeout=8, context=ctx) as r:
                resp = json.load(r)
                kullanim = resp.get('usage',{}).get('total_tokens',50)
                gun_key = f"{self.bugun}_{self.aktif}"
                self.gunluk_kullanim[gun_key] = self.gunluk_kullanim.get(gun_key,0) + kullanim
                kat = resp['choices'][0]['message']['content'].strip()
                # Bilinen kategori mi?
                for k in KATEGORILER:
                    if k.lower() in kat.lower(): return k
                return None
        except urllib.error.HTTPError as e:
            if e.code == 429:
                gun_key = f"{self.bugun}_{self.aktif}"
                self.gunluk_kullanim[gun_key] = 14000  # Tükenmiş say
            return None
        except: return None

groq = GroqAI()

# ══ KATEGORİ YÖNETİMİ ══
def kategori_istatistik(haberler):
    """Her kategoriden kaç haber var"""
    stats = defaultdict(list)
    for i, h in enumerate(haberler):
        kat = h.get('kategori', 'Gündem')
        stats[kat].append(i)
    return stats

def arsive_al(haberler, kat, max_kat=KAT_MAX_HABER):
    """Kategori MAX_HABER'i aştıysa en eskileri arşive al"""
    kat_idxler = [i for i, h in enumerate(haberler) if h.get('kategori') == kat]
    if len(kat_idxler) <= max_kat:
        return haberler, 0

    # Tarih sırasına göre sırala (eski önce)
    kat_idxler.sort(key=lambda i: haberler[i].get('tarih', ''))
    silinecek = kat_idxler[:len(kat_idxler) - max_kat]

    # Arşive al (durum=arsiv)
    for i in silinecek:
        haberler[i]['durum'] = 'arsiv'

    return haberler, len(silinecek)

def repo_boyut_kontrol(haberler, max_mb=REPO_MAX_MB):
    """Yaklaşık boyut kontrolü — aşıldıysa en eski arşiv haberlerini sil"""
    # JSON boyutunu tahmin et (her haber ~2KB)
    tahmini_mb = len(haberler) * 2 / 1024
    if tahmini_mb < max_mb * 0.7:
        return haberler, 0

    # Arşivdeki en eski haberleri sil
    arsiv = [(i, h) for i, h in enumerate(haberler) if h.get('durum') == 'arsiv']
    arsiv.sort(key=lambda x: x[1].get('tarih', ''))

    silme_sayisi = max(50, len(arsiv) // 4)  # En az 50 veya %25'i sil
    silinecek_idx = {i for i, _ in arsiv[:silme_sayisi]}

    yeni = [h for i, h in enumerate(haberler) if i not in silinecek_idx]
    log(f"Repo boyut: {tahmini_mb:.0f}MB tahmini, {silme_sayisi} arşiv haberi silindi")
    return yeni, silme_sayisi

# ══ RSS ══
def gorsel_bul(item, kaynak):
    for attr in ['media_content', 'media_thumbnail']:
        v = getattr(item, attr, None)
        if v and len(v) > 0:
            url = v[0].get('url', '')
            if url: return url
    if hasattr(item, 'enclosures') and item.enclosures:
        for enc in item.enclosures:
            if 'image' in enc.get('type', ''):
                return enc.get('href', '') or enc.get('url', '')
    summary = getattr(item, 'summary', '') or ''
    m = re.search(r'<img[^>]+src=["\']([^"\']{20,})["\']', summary)
    if m:
        url = m.group(1)
        if url.startswith('http'): return url
    seed = hashlib.md5(f"{kaynak}{getattr(item,'title','')}".encode()).hexdigest()[:8]
    return f"https://picsum.photos/seed/{seed}/800/450"

def rss_cek(url, limit=20):
    try:
        import feedparser
        req = urllib.request.Request(url, headers={'User-Agent':'Mozilla/5.0 GelHupBot/3.0'})
        with urllib.request.urlopen(req, timeout=12, context=ctx) as r:
            feed = feedparser.parse(r.read())
        items = []
        for entry in feed.entries[:limit]:
            title = getattr(entry, 'title', '') or ''
            link  = getattr(entry, 'link',  '') or ''
            summary = html_temizle(getattr(entry, 'summary', '') or '')
            tarih = None
            if hasattr(entry, 'published_parsed') and entry.published_parsed:
                try: tarih = datetime(*entry.published_parsed[:6], tzinfo=timezone.utc).isoformat()
                except: pass
            if not tarih: tarih = datetime.now(timezone.utc).isoformat()
            if title and link:
                items.append({'baslik':title.strip(),'link':link,'ozet':summary,'tarih':tarih,'_entry':entry})
        return items
    except Exception as e:
        log(f"RSS hata ({url[:50]}): {e}")
        return []

# ══ SAHTEt YORUM ══
ISIMLER = ["Ahmet Y.","Fatma K.","Mehmet D.","Zeynep A.","Mustafa Ş.","Ayşe B.",
           "Hasan T.","Emine C.","İbrahim Ö.","Hatice G.","Murat E.","Elif S.",
           "Ali R.","Büşra N.","Emre K.","Cansu M.","Ömer F.","Merve D."]

YORUM_SABLONLARI = {
    "Spor":      ["Harika bir maç!","Takımımız bu sezon çok iyi.","Teknik direktör doğru kararlar alıyor.","Tribünler dolup taşıyordu."],
    "Ekonomi":   ["Fiyatlar artmaya devam ediyor.","Ekonomi haberleri endişe verici.","Umarım daha iyi günler gelir.","Bu gelişmeler önemli."],
    "Siyaset":   ["Bu konuyu yakından takip ediyorum.","Önemli bir gelişme.","Vatandaş olarak dikkat etmek gerekiyor."],
    "Teknoloji": ["Teknoloji haber yapmaya devam ediyor.","İlginç bir gelişme!","Bunu merak ediyordum, teşekkürler."],
    "Sağlık":    ["Sağlık haberleri çok önemli.","Bu bilgileri paylaşın lütfen.","Dikkat etmek gerekiyor."],
    "Magazin":   ["İlginç bir haber!","Sosyal medyada da çok konuşuldu.","Şaşırtıcı."],
    "default":   ["Faydalı bilgi, teşekkürler.","Bu haberi paylaşıyorum.","Önemli bir konu.","GelHup'tan takip ediyorum."]
}

def sahte_yorum_uret(haber):
    import random
    kat = haber.get('kategori', 'default')
    sablonlar = YORUM_SABLONLARI.get(kat, YORUM_SABLONLARI['default'])
    sayi = random.randint(1, 3)
    yorumlar = []
    kullanilan = set()
    for _ in range(sayi):
        metin = random.choice(sablonlar)
        while metin in kullanilan and len(kullanilan) < len(sablonlar):
            metin = random.choice(sablonlar)
        kullanilan.add(metin)
        try:
            base_tarih = datetime.fromisoformat(haber.get('tarih','').replace('Z','+00:00'))
            yorum_tarih = (base_tarih + timedelta(minutes=random.randint(5,120))).isoformat()
        except:
            yorum_tarih = datetime.now(timezone.utc).isoformat()
        yorumlar.append({
            "id": str(int(time.time()*1000)) + str(random.randint(0,999)),
            "haber_slug": haber.get('slug',''),
            "ad": random.choice(ISIMLER),
            "metin": metin,
            "tarih": yorum_tarih,
            "durum": "onaylandi",
            "begeni": random.randint(0, 8),
            "sahte": True
        })
    return yorumlar

# ══ SİTEMAP + PING ══
def sitemap_guncelle(haberler):
    aktif = [h for h in haberler if h.get('durum') == 'yayinda']
    # JSON sitemap (JS için)
    sitemap_data = {
        'guncelleme': datetime.now(timezone.utc).isoformat(),
        'toplam': len(aktif),
        'haberler': [{'slug':h.get('slug',''),'baslik':h.get('baslik',''),'tarih':h.get('tarih',''),'kategori':h.get('kategori','')} for h in aktif[:300]]
    }
    dosya_yaz(DATA / 'sitemap_haberler.json', sitemap_data)

    # XML sitemap
    urls = ['<?xml version="1.0" encoding="UTF-8"?>',
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
            f'  <url><loc>{SITE_URL}/</loc><changefreq>hourly</changefreq><priority>1.0</priority></url>']
    for h in aktif[:1000]:
        slug = h.get('slug','')
        if not slug: continue
        try: tarih_str = datetime.fromisoformat(h['tarih'].replace('Z','+00:00')).strftime('%Y-%m-%d')
        except: tarih_str = datetime.now().strftime('%Y-%m-%d')
        urls.append(f'  <url><loc>{SITE_URL}/haber/index.html?slug={slug}</loc><lastmod>{tarih_str}</lastmod><changefreq>never</changefreq><priority>0.6</priority></url>')
    urls.append('</urlset>')

    with open(BASE / 'sitemap.xml', 'w', encoding='utf-8') as f:
        f.write('\n'.join(urls))

    log(f"Sitemap: {len(aktif)} aktif haber")

    # Ping
    for ping_url in [
        f"https://www.google.com/ping?sitemap={urllib.parse.quote(SITE_URL+'/sitemap.xml')}",
        f"https://www.bing.com/ping?sitemap={urllib.parse.quote(SITE_URL+'/sitemap.xml')}",
    ]:
        try:
            req = urllib.request.Request(ping_url, headers={'User-Agent':'GelHupBot/3.0'})
            with urllib.request.urlopen(req, timeout=5, context=ctx) as r:
                log(f"Ping OK: {ping_url[:40]}... ({r.status})")
        except: pass

# ══ ANA FONKSİYON ══
def main():
    log("╔══════════════════════════════════════════╗")
    log("║  GelHup Otomatik Haber Sistemi v3        ║")
    log("╚══════════════════════════════════════════╝")

    # Ayarları oku
    ayarlar = dosya_oku(DATA / 'ayarlar.json')
    oto = ayarlar.get('oto_haber', {})

    if not oto.get('aktif', True):
        log("Sistem kapalı."); return

    # Zaman kontrolü
    aralik = float(oto.get('aralik_saat') or 1)
    son = oto.get('son_cekme', '')
    if son:
        try:
            gecen = (datetime.now(timezone.utc) - datetime.fromisoformat(son.replace('Z','+00:00'))).total_seconds() / 3600
            if gecen < aralik:
                log(f"Erken. {gecen:.1f}/{aralik}h geçti. Atlanıyor."); return
        except: pass

    her_kat_max = int(oto.get('kat_max_haber') or KAT_MAX_HABER)
    her_seferinde = int(oto.get('maks_haber_sayisi') or 8)

    # RSS kaynakları
    kaynaklar = oto.get('rss_kaynaklar', [
        {"ad":"TRT Haber","url":"https://www.trthaber.com/sondakika.rss","kat":"Son Dakika","aktif":True},
        {"ad":"NTV","url":"https://www.ntv.com.tr/son-dakika.rss","kat":"Son Dakika","aktif":True},
        {"ad":"AA Güncel","url":"https://www.aa.com.tr/tr/rss/default?cat=guncel","kat":"Gündem","aktif":True},
        {"ad":"AA Türkiye","url":"https://www.aa.com.tr/tr/rss/default?cat=turkiye","kat":"Gündem","aktif":True},
        {"ad":"CNN Türk","url":"https://www.cnnturk.com/feed/rss/all/news","kat":"Gündem","aktif":True},
        {"ad":"Sabah","url":"https://www.sabah.com.tr/rss/anasayfa.xml","kat":"Gündem","aktif":True},
        {"ad":"Habertürk","url":"https://www.haberturk.com/rss","kat":"Gündem","aktif":True},
        {"ad":"Cumhuriyet","url":"https://www.cumhuriyet.com.tr/rss/son_dakika.xml","kat":"Siyaset","aktif":True},
        {"ad":"AA Ekonomi","url":"https://www.aa.com.tr/tr/rss/default?cat=ekonomi","kat":"Ekonomi","aktif":True},
        {"ad":"TRT Spor","url":"https://www.trtspor.com.tr/rss/haber.rss","kat":"Spor","aktif":True},
        {"ad":"Sporx","url":"https://www.sporx.com/rss/","kat":"Spor","aktif":True},
        {"ad":"Webtekno","url":"https://www.webtekno.com/rss.xml","kat":"Teknoloji","aktif":True},
        {"ad":"AA Dünya","url":"https://www.aa.com.tr/tr/rss/default?cat=dunya","kat":"Dünya","aktif":True},
        {"ad":"AA Yaşam","url":"https://www.aa.com.tr/tr/rss/default?cat=yasam","kat":"Yaşam","aktif":True},
    ])
    aktif_kaynaklar = [k for k in kaynaklar if k.get('aktif', True)]

    # Mevcut haberler
    hbr_data = dosya_oku(DATA / 'haberler.json', {'haberler': []})
    haberler = hbr_data.get('haberler', [])

    mevcut_basliklar = {h['baslik'].lower().strip() for h in haberler if h.get('baslik')}
    mevcut_linkler   = {h['kaynak_url'] for h in haberler if h.get('kaynak_url')}

    kufur = set(ayarlar.get('kufur_listesi', []))
    def kufur_var(metin): return any(k in metin.lower() for k in kufur)

    log(f"Mevcut: {len(haberler)} haber | Hedef: {her_seferinde} yeni")

    # RSS çek
    adaylar = []
    for kaynak in aktif_kaynaklar:
        if len(adaylar) >= her_seferinde * 4: break
        log(f"→ {kaynak['ad']}")
        items = rss_cek(kaynak['url'])
        for item in items:
            bl = item['baslik'].lower().strip()
            if bl in mevcut_basliklar or item['link'] in mevcut_linkler: continue
            if kufur_var(item['baslik']) or kufur_var(item['ozet']): continue
            adaylar.append({**item, '_kaynak': kaynak})
            mevcut_basliklar.add(bl)
            mevcut_linkler.add(item['link'])

    log(f"Toplam aday: {len(adaylar)}")

    # İşle + kategori ata
    yeni_haberler = []
    groq_kullanim = 0

    for item in adaylar[:her_seferinde * 2]:
        if len(yeni_haberler) >= her_seferinde: break
        kaynak = item['_kaynak']

        # Kategori: önce Groq, sonra kelime
        kat = None
        if groq.keyler:
            kat = groq.kategori_bul(item['baslik'], item['ozet'])
            if kat: groq_kullanim += 1

        if not kat:
            kat = kategori_bul_kelime(item['baslik'], item['ozet'], kaynak.get('kat',''))

        gorsel = gorsel_bul(item['_entry'], kaynak['ad'])
        slug   = slug_olustur(item['baslik'])
        puan   = 7 if kat == 'Son Dakika' else 5

        haber = {
            'id':          str(int(time.time()*1000)) + str(len(yeni_haberler)),
            'baslik':      item['baslik'],
            'slug':        slug,
            'ozet':        item['ozet'],
            'icerik':      (f"<p>{item['ozet']}</p>\n" if item['ozet'] else '') +
                           f'<p><strong>Kaynak:</strong> <a href="{item["link"]}" target="_blank" rel="noopener">{kaynak["ad"]}</a></p>',
            'gorsel':      gorsel,
            'kategori':    kat,
            'kaynak':      kaynak['ad'],
            'kaynak_url':  item['link'],
            'tarih':       item['tarih'],
            'durum':       'yayinda',
            'goruntulenme':0,
            'begeni':      0,
            'begenmeme':   0,
            'onem_puani':  puan,
            'one_cikan':   puan >= 7,
            'slider':      puan >= 8,
            'son_dakika':  kat == 'Son Dakika',
            'manset':      False,
            'oto':         True,
        }
        yeni_haberler.append(haber)
        log(f"  ✓ [{kat}] {item['baslik'][:50]}")

    if groq_kullanim > 0:
        log(f"Groq AI: {groq_kullanim} haber kategorize edildi")

    if not yeni_haberler:
        log("Yeni haber bulunamadı.")
    else:
        haberler = yeni_haberler + haberler

        # ── KATEGORİ DOLULUK KONTROLÜ ──
        arsiv_toplam = 0
        for kat in KATEGORILER:
            haberler, arsivlenen = arsive_al(haberler, kat, her_kat_max)
            if arsivlenen > 0:
                log(f"  Arşiv: {kat} → {arsivlenen} haber arşivlendi")
                arsiv_toplam += arsivlenen

        # ── REPO BOYUT KONTROLÜ ──
        haberler, silinen = repo_boyut_kontrol(haberler)

        # ── GENEL MAX ──
        aktif_haberler = [h for h in haberler if h.get('durum') == 'yayinda']
        if len(aktif_haberler) > TOPLAM_MAX:
            # En eski aktif haberler arşive
            aktif_haberler.sort(key=lambda h: h.get('tarih',''))
            fazla = len(aktif_haberler) - TOPLAM_MAX
            silinecek_sluglar = {h['slug'] for h in aktif_haberler[:fazla]}
            for h in haberler:
                if h.get('slug') in silinecek_sluglar and h.get('durum') == 'yayinda':
                    h['durum'] = 'arsiv'
            log(f"Genel max: {fazla} haber arşivlendi")

        hbr_data['haberler'] = haberler
        dosya_yaz(DATA / 'haberler.json', hbr_data)

        aktif_sayisi = sum(1 for h in haberler if h.get('durum') == 'yayinda')
        arsiv_sayisi = sum(1 for h in haberler if h.get('durum') == 'arsiv')
        log(f"✓ {len(yeni_haberler)} yeni | Toplam aktif: {aktif_sayisi} | Arşiv: {arsiv_sayisi}")

    # ── SAHTEt YORUM ──
    if oto.get('sahte_yorum_aktif', True) and yeni_haberler:
        try:
            yor_data = dosya_oku(DATA / 'yorumlar.json', {'yorumlar': []})
            mevcut_sluglar = {y['haber_slug'] for y in yor_data.get('yorumlar', [])}
            yeni_yorumlar = []
            for h in yeni_haberler:
                if h.get('slug') and h['slug'] not in mevcut_sluglar:
                    yeni_yorumlar.extend(sahte_yorum_uret(h))
            if yeni_yorumlar:
                yor_data['yorumlar'].extend(yeni_yorumlar)
                dosya_yaz(DATA / 'yorumlar.json', yor_data)
                log(f"✓ {len(yeni_yorumlar)} sahte yorum eklendi")
        except Exception as e:
            log(f"Yorum hatası: {e}")

    # ── AYARLAR GÜNCELLE ──
    ayarlar.setdefault('oto_haber', {})
    ayarlar['oto_haber']['son_cekme']    = datetime.now(timezone.utc).isoformat()
    ayarlar['oto_haber']['son_eklenen']  = len(yeni_haberler)
    ayarlar['oto_haber']['toplam_haber'] = len(haberler)
    dosya_yaz(DATA / 'ayarlar.json', ayarlar)

    # ── SİTEMAP + PING ──
    sitemap_guncelle(haberler)

    log("═" * 44)
    log("Tamamlandı!")

if __name__ == '__main__':
    main()
