#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GelHup Otomatik Haber Çekici v2
- ayarlar.json'dan config okur
- RSS kaynaklardan haber çeker
- Groq AI ile kategori + manşet tespiti yapar
- API havuzu: birden fazla key, günlük limit yönetimi
- haberler.json'a ekler
- Sitemap günceller
"""

import json, os, re, time, ssl, hashlib, urllib.request, urllib.parse
from datetime import datetime, timezone, timedelta
from pathlib import Path

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE

BASE = Path(__file__).parent.parent
DATA = BASE / 'data'

def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)

def dosya_oku(yol):
    try:
        with open(yol, 'r', encoding='utf-8') as f:
            return json.load(f)
    except:
        return {}

def dosya_yaz(yol, data):
    Path(yol).parent.mkdir(parents=True, exist_ok=True)
    with open(yol, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def slug_olustur(baslik):
    h = {'ı':'i','İ':'i','ç':'c','Ç':'c','ş':'s','Ş':'s',
         'ğ':'g','Ğ':'g','ü':'u','Ü':'u','ö':'o','Ö':'o'}
    s = baslik.lower()
    for k, v in h.items():
        s = s.replace(k, v)
    s = re.sub(r'[^a-z0-9]+', '-', s)
    return s.strip('-')[:70]

def html_temizle(html):
    if not html:
        return ''
    html = re.sub(r'<[^>]+>', ' ', html)
    html = re.sub(r'\s+', ' ', html)
    return html.strip()[:1500]  # 600'den 1500'e çıkardık — daha uzun özet

# ══════════════════════════════════════════════
# GROQ API HAVUZ SİSTEMİ
# ══════════════════════════════════════════════

class GroqHavuz:
    """
    Birden fazla Groq API key'ini yönetir.
    - Günlük limit dolunca bir sonraki key'e geçer
    - Her key için kullanım sayısını izler
    - Tüm keyler tükendiyse AI olmadan devam eder
    """
    
    def __init__(self, api_keyler, limit_per_key=14400):
        self.keyler = api_keyler  # list of str
        self.limit = limit_per_key
        self.kullanim_dosyasi = DATA / '_groq_kullanim.json'
        self.kullanim = self._kullanim_oku()
        self.aktif_idx = self._aktif_bul()
        
    def _kullanim_oku(self):
        try:
            d = dosya_oku(self.kullanim_dosyasi)
            # Bugünün verisi mi?
            bugun = datetime.now().strftime('%Y-%m-%d')
            if d.get('tarih') != bugun:
                return {'tarih': bugun, 'keyler': {}}
            return d
        except:
            return {'tarih': datetime.now().strftime('%Y-%m-%d'), 'keyler': {}}
    
    def _kullanim_kaydet(self):
        dosya_yaz(self.kullanim_dosyasi, self.kullanim)
    
    def _aktif_bul(self):
        """Limiti dolmamış ilk key'i bul"""
        for i, key in enumerate(self.keyler):
            kullanim = self.kullanim['keyler'].get(str(i), 0)
            if kullanim < self.limit:
                return i
        return -1  # Hepsi doldu
    
    def uygun_key(self):
        if self.aktif_idx == -1:
            return None
        return self.keyler[self.aktif_idx]
    
    def kullanim_artir(self, token_sayisi=100):
        if self.aktif_idx == -1:
            return
        idx_str = str(self.aktif_idx)
        self.kullanim['keyler'][idx_str] = self.kullanim['keyler'].get(idx_str, 0) + token_sayisi
        # Limit doldu mu?
        if self.kullanim['keyler'][idx_str] >= self.limit:
            log(f"Key #{self.aktif_idx} günlük limit doldu, sonrakine geçiliyor...")
            self.aktif_idx = -1
            # Bir sonraki key'i bul
            for i, key in enumerate(self.keyler):
                if i <= self.aktif_idx:
                    continue
                if self.kullanim['keyler'].get(str(i), 0) < self.limit:
                    self.aktif_idx = i
                    log(f"Key #{self.aktif_idx} aktif.")
                    break
        self._kullanim_kaydet()
    
    def groq_isle(self, prompt, model="llama-3.1-8b-instant", max_tokens=200):
        """Groq API'ya istek at"""
        key = self.uygun_key()
        if not key:
            return None
        
        try:
            payload = {
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": max_tokens,
                "temperature": 0.3
            }
            
            req = urllib.request.Request(
                "https://api.groq.com/openai/v1/chat/completions",
                data=json.dumps(payload).encode(),
                headers={
                    "Authorization": f"Bearer {key}",
                    "Content-Type": "application/json"
                }
            )
            
            with urllib.request.urlopen(req, timeout=10, context=ctx) as r:
                resp = json.load(r)
                self.kullanim_artir(resp.get('usage', {}).get('total_tokens', 100))
                return resp['choices'][0]['message']['content'].strip()
        
        except urllib.error.HTTPError as e:
            if e.code == 429:  # Rate limit
                log(f"Rate limit! Key #{self.aktif_idx} geçici limit.")
                self.kullanim_artir(self.limit)  # Bu key'i tükenmiş say
            elif e.code == 401:
                log(f"Geçersiz API key #{self.aktif_idx}")
                self.kullanim_artir(self.limit)
            else:
                log(f"Groq API hata: {e.code}")
            return None
        except Exception as e:
            log(f"Groq bağlantı hatası: {e}")
            return None


# ══════════════════════════════════════════════
# AI KATEGORİ + MANŞET TESPİTİ
# ══════════════════════════════════════════════

KATEGORI_LISTESI = [
    "Son Dakika", "Yerel", "Siyaset", "Ekonomi", "Dünya",
    "Spor", "Magazin", "Teknoloji", "Sağlık", "Kültür-Sanat", "Yaşam", "Gündem"
]

# Kelime bazlı fallback (AI yoksa)
KELIME_KATEGORILER = {
    "Spor":        ["futbol","basketbol","voleybol","galatasaray","fenerbahçe","beşiktaş",
                    "trabzonspor","süper lig","şampiyonlar","maç","gol","transfer","teknik direktör",
                    "hakem","kupası","olimpiyat","sporcu","atlet","tenisçi","yüzücü","boksör",
                    "aek","milan","real madrid","barcelona","liverpool","champion","uefa","fifa",
                    "nba","formula 1","motogp","bisiklet turu","atletizm","güreş","judo","karate"],
    "Ekonomi":     ["dolar","euro","faiz","enflasyon","merkez bankası","borsa","döviz","altın",
                    "piyasa","ihracat","ithalat","gsyh","büyüme","işsizlik","ticaret","vergi",
                    "bütçe","fiyat","zam","indirim","kredi","banka","asgari ücret","türk lirası",
                    "yatırım","sermaye","holding","ihale","konkordato","iflas","teşvik","osb",
                    "konut","inşaat","emlak","kira","satılık","döviz kuru","altın fiyatı"],
    "Teknoloji":   ["yapay zeka","ai","iphone","android","google","microsoft","apple","tesla",
                    "uzay","roket","nasa","teknoloji","dijital","internet","sosyal medya",
                    "chatgpt","robot","drone","elektrikli araç","5g","siber güvenlik","hacker",
                    "uygulama","yazılım","donanım","chip","işlemci","web3","blockchain","kripto"],
    "Sağlık":      ["hastalık","virüs","aşı","hastane","doktor","ilaç","kanser","kalp","pandemi",
                    "grip","covid","ameliyat","tedavi","tanı","obezite","diyabet","alzheimer",
                    "psikoloji","sağlık bakanlığı","klinik","eczane","sağlıklı yaşam","beslenme",
                    "egzersiz","rehabilitasyon","organ nakli","acil servis","ambulans"],
    "Magazin":     ["şarkıcı","oyuncu","dizi","film","sinema","müzik","konser","düğün","boşanma",
                    "ilişki","ünlü","magazin","model","moda","güzellik","yarışma","reality",
                    "fenomen","influencer","sanatçı","yönetmen","televizyon","netflix","youtube",
                    "instagram","tiktok","sosyal medya fenomeni","manşet","dedikodu"],
    "Siyaset":     ["cumhurbaşkanı","başbakan","bakan","meclis","seçim","parti","chp","akp","mhp",
                    "hdp","dem parti","milletvekili","hükümet","muhalefet","anayasa","kanun","yasa",
                    "siyaset","politika","erdoğan","kılıçdaroğlu","özel","tbmm","bakanlık",
                    "belediye başkanı","il başkanı","parti genel başkanı","ittifak","koalisyon",
                    "yargıtay","anayasa mahkemesi","danıştay","savcı","hakim","dava","tutuklama"],
    "Dünya":       ["abd","rusya","ukrayna","çin","avrupa","nato","bm","savaş","ateşkes","lider",
                    "dışişleri","diplomat","uluslararası","küresel","biden","putin","trump","xi",
                    "israel","filistin","ortadoğu","suriye","irak","iran","mısır","almanya",
                    "fransa","ingiltere","yunanistan","ab","euro bölgesi","g20","g7","dünya bankası"],
    "Yerel":       ["ilçe","mahalle","belediye","vali","kaymakam","köy","cadde","sokak","park",
                    "semt","bulvar","meydan","esnaf","mahalle muhtarı","kentsel dönüşüm"],
    "Son Dakika":  ["son dakika","acil","flaş","kritik","önemli","duyuru","uyarı",
                    "hayatını kaybetti","öldü","yaralandı","tutuklandı","gözaltına alındı",
                    "istifa etti","atandı","deprem","sel","yangın","kaza","patlama"],
    "Kültür-Sanat":["tiyatro","sergi","müze","sanat","kültür","edebiyat","roman","kitap","resim",
                    "heykel","mimari","arkeoloji","tarihi eser","kültürel miras","opera","bale"],
    "Yaşam":       ["tarif","yemek","seyahat","turizm","tatil","eğitim","okul","üniversite",
                    "öğrenci","çevre","doğa","hayvan","evcil","bahçe","ev","dekorasyon",
                    "diyet","yoga","meditasyon","ilişki tavsiyesi","çocuk yetiştirme"],
}

def kelime_ile_kategori_bul(baslik, ozet=''):
    """Kelime eşleştirme ile kategori tahmin et"""
    metin = (baslik + ' ' + ozet).lower()
    puan = {}
    for kat, kelimeler in KELIME_KATEGORILER.items():
        p = sum(1 for k in kelimeler if k in metin)
        if p > 0:
            puan[kat] = p
    if puan:
        return max(puan, key=puan.get)
    return "Gündem"

def ai_kategori_bul(groq, baslik, ozet=''):
    """Groq AI ile kategori ve manşet kararı"""
    if not groq or not groq.uygun_key():
        return kelime_ile_kategori_bul(baslik, ozet), False, 0
    
    prompt = f"""Türkçe haber başlığını analiz et ve JSON formatında yanıt ver.

Haber: "{baslik}"
Özet: "{ozet[:200] if ozet else ''}"

Kategoriler: {', '.join(KATEGORI_LISTESI)}

JSON yanıt (başka hiçbir şey yazma):
{{
  "kategori": "<kategori adı>",
  "manset": <true/false - önemli, dikkat çekici haber mi?>,
  "one_cikan": <true/false - öne çıkan haberlerde gösterilsin mi?>,
  "onem_puani": <1-10 arası önem puanı>
}}"""
    
    yanit = groq.groq_isle(prompt, max_tokens=100)
    if not yanit:
        kat = kelime_ile_kategori_bul(baslik, ozet)
        return kat, False, 5
    
    try:
        # JSON çıkar
        json_match = re.search(r'\{[^}]+\}', yanit, re.DOTALL)
        if json_match:
            veri = json.loads(json_match.group())
            kat = veri.get('kategori', 'Gündem')
            if kat not in KATEGORI_LISTESI:
                kat = kelime_ile_kategori_bul(baslik, ozet)
            manset = bool(veri.get('manset', False))
            puan = int(veri.get('onem_puani', 5))
            return kat, manset, puan
    except:
        pass
    
    return kelime_ile_kategori_bul(baslik, ozet), False, 5


# ══════════════════════════════════════════════
# RSS ÇEKİCİ
# ══════════════════════════════════════════════

def gorsel_bul(item, kaynak_adi):
    """RSS item'dan görsel URL'si bul"""
    # media:content
    gorsel = getattr(item, 'media_content', None)
    if gorsel and len(gorsel) > 0:
        url = gorsel[0].get('url', '')
        if url: return url
    
    # media:thumbnail
    thumb = getattr(item, 'media_thumbnail', None)
    if thumb and len(thumb) > 0:
        url = thumb[0].get('url', '')
        if url: return url
    
    # enclosures
    if hasattr(item, 'enclosures') and item.enclosures:
        for enc in item.enclosures:
            if 'image' in enc.get('type', ''):
                return enc.get('href', '') or enc.get('url', '')
    
    # summary içinde img tag
    summary = getattr(item, 'summary', '') or getattr(item, 'content', [{}])[0].get('value', '') if hasattr(item, 'content') and item.content else ''
    if not summary:
        summary = getattr(item, 'summary', '') or ''
    img_match = re.search(r'<img[^>]+src=["\']([^"\']{20,})["\']', summary)
    if img_match:
        url = img_match.group(1)
        if url.startswith('http') and any(ext in url.lower() for ext in ['.jpg', '.jpeg', '.png', '.webp', '.gif']):
            return url
    
    # Kategori bazlı güzel placeholder
    seed = hashlib.md5(kaynak_adi.encode()).hexdigest()[:8]
    return f'https://picsum.photos/seed/{seed}/800/450'

def video_bul(item):
    """RSS item'dan video URL'si bul"""
    # YouTube link
    link = getattr(item, 'link', '')
    if 'youtube.com' in link or 'youtu.be' in link:
        return link
    
    # enclosure video
    if hasattr(item, 'enclosures') and item.enclosures:
        for enc in item.enclosures:
            if 'video' in enc.get('type', ''):
                return enc.get('href', '') or enc.get('url', '')
    return None

def rss_cek(url, limit=15):
    """RSS feed'den haberleri çek"""
    try:
        import feedparser
        
        req = urllib.request.Request(url, headers={
            'User-Agent': 'Mozilla/5.0 (compatible; GelHupBot/1.0)'
        })
        with urllib.request.urlopen(req, timeout=12, context=ctx) as r:
            content = r.read()
        
        feed = feedparser.parse(content)
        items = []
        
        for entry in feed.entries[:limit]:
            title = getattr(entry, 'title', '') or ''
            link  = getattr(entry, 'link', '') or ''
            summary = html_temizle(
                getattr(entry, 'summary', '') or
                (getattr(entry, 'content', [{}])[0].get('value', '') if hasattr(entry, 'content') and entry.content else '')
            )
            
            tarih = None
            if hasattr(entry, 'published_parsed') and entry.published_parsed:
                try:
                    tarih = datetime(*entry.published_parsed[:6], tzinfo=timezone.utc).isoformat()
                except: pass
            if not tarih:
                tarih = datetime.now(timezone.utc).isoformat()
            
            if title and link:
                items.append({
                    'baslik': title.strip(),
                    'link': link,
                    'ozet': summary,
                    'tarih': tarih,
                    '_entry': entry
                })
        
        return items
    except Exception as e:
        log(f"RSS hata ({url[:50]}): {e}")
        return []


# ══════════════════════════════════════════════
# ANA FONKSİYON
# ══════════════════════════════════════════════

def main():
    log("╔══════════════════════════════════════╗")
    log("║  GelHup Otomatik Haber Çekici v2    ║")
    log("╚══════════════════════════════════════╝")
    
    # Ayarları oku
    ayarlar = dosya_oku(DATA / 'ayarlar.json')
    oto = ayarlar.get('oto_haber', {})
    
    if not oto.get('aktif', True):
        log("Otomatik haber kapalı. Çıkılıyor.")
        return
    
    # Zaman kontrolü
    aralik_saat = float(oto.get('aralik_saat') or 1)
    son_cekme = oto.get('son_cekme', '')
    
    if son_cekme:
        try:
            son = datetime.fromisoformat(son_cekme.replace('Z', '+00:00'))
            gecen = (datetime.now(timezone.utc) - son).total_seconds() / 3600
            if gecen < aralik_saat:
                log(f"Son çekmeden {gecen:.1f} saat geçti. Limit: {aralik_saat}h. Atlanıyor.")
                return
        except: pass
    
    maks_haber = int(oto.get('maks_haber_sayisi') or 5)
    maks_toplam = int(oto.get('maks_toplam_haber') or 500)
    
    # Groq API havuzunu kur
    groq_keyler = oto.get('groq_api_keyler', [])
    # Env'den de al (GitHub Secrets)
    env_key = os.environ.get('GROQ_API_KEY', '')
    if env_key and env_key not in groq_keyler:
        groq_keyler.insert(0, env_key)
    # Birden fazla env key (GROQ_API_KEY_1, GROQ_API_KEY_2 ...)
    for i in range(1, 10):
        k = os.environ.get(f'GROQ_API_KEY_{i}', '')
        if k and k not in groq_keyler:
            groq_keyler.append(k)
    
    groq = GroqHavuz(groq_keyler) if groq_keyler else None
    if groq and groq.uygun_key():
        log(f"Groq AI aktif. {len(groq_keyler)} key, aktif key #{groq.aktif_idx}")
    else:
        log("Groq AI yok. Kelime bazlı kategori kullanılacak.")
        groq = None
    
    # RSS kaynakları
    rss_kaynaklar = oto.get('rss_kaynaklar', [
        {'ad': 'TRT Haber',    'url': 'https://www.trthaber.com/sondakika.rss',               'aktif': True},
        {'ad': 'NTV',          'url': 'https://www.ntv.com.tr/son-dakika.rss',                 'aktif': True},
        {'ad': 'Sözcü',        'url': 'https://www.sozcu.com.tr/rss/gundem.xml',               'aktif': True},
        {'ad': 'Hürriyet',     'url': 'https://www.hurriyet.com.tr/rss/gundem',                'aktif': True},
        {'ad': 'Milliyet',     'url': 'https://www.milliyet.com.tr/rss/rssNew/gundemRss.xml',  'aktif': True},
        {'ad': 'CNN Türk',     'url': 'https://www.cnnturk.com/feed/rss/all/news',             'aktif': True},
        {'ad': 'Sabah',        'url': 'https://www.sabah.com.tr/rss/anasayfa.xml',             'aktif': True},
        {'ad': 'Sporx',        'url': 'https://www.sporx.com/rss/',                            'aktif': True},
        {'ad': 'Fanatik',      'url': 'https://www.fanatik.com.tr/rss/',                       'aktif': True},
    ])
    
    # Sadece aktif kaynaklar
    rss_kaynaklar = [k for k in rss_kaynaklar if k.get('aktif', True)]
    
    # Mevcut haberler
    haberler_data = dosya_oku(DATA / 'haberler.json')
    if 'haberler' not in haberler_data:
        haberler_data['haberler'] = []
    
    mevcut = haberler_data['haberler']
    mevcut_basliklar = {h['baslik'].lower().strip() for h in mevcut if h.get('baslik')}
    mevcut_linkler   = {h['kaynak_url'] for h in mevcut if h.get('kaynak_url')}
    
    log(f"Mevcut haber: {len(mevcut)} | Hedef: {maks_haber} yeni haber")
    
    # Küfür filtresi
    kufur = set(ayarlar.get('kufur_listesi', []))
    
    def kufur_var_mi(metin):
        m = metin.lower()
        return any(k in m for k in kufur)
    
    # Tüm kaynaklardan haber topla
    aday_haberler = []
    
    for kaynak in rss_kaynaklar:
        if len(aday_haberler) >= maks_haber * 4:
            break
        
        log(f"→ {kaynak['ad']}")
        items = rss_cek(kaynak['url'])
        
        for item in items:
            bl = item['baslik'].lower().strip()
            if bl in mevcut_basliklar:
                continue
            if item['link'] in mevcut_linkler:
                continue
            if kufur_var_mi(item['baslik']) or kufur_var_mi(item['ozet']):
                continue
            
            aday_haberler.append({**item, '_kaynak': kaynak})
            mevcut_basliklar.add(bl)
            mevcut_linkler.add(item['link'])
    
    log(f"Toplam aday: {len(aday_haberler)}")
    
    # Haberleri işle + AI kategori
    yeni_haberler = []
    ai_kullandi = 0
    
    for item in aday_haberler[:maks_haber * 2]:
        if len(yeni_haberler) >= maks_haber:
            break
        
        kaynak = item['_kaynak']
        entry  = item['_entry']
        
        # Kategori tespiti
        if groq and groq.uygun_key():
            kat, manset, puan = ai_kategori_bul(groq, item['baslik'], item['ozet'])
            ai_kullandi += 1
        else:
            kat = kelime_ile_kategori_bul(item['baslik'], item['ozet'])
            manset = False
            puan = 5
        
        # Manşet kontrolü: puan >= 7 ise öne çıkar
        one_cikan = puan >= 7
        slider_ekle = puan >= 8
        son_dakika = kat == 'Son Dakika' or ('son dakika' in item['baslik'].lower())
        
        gorsel = gorsel_bul(entry, kaynak['ad'])
        video  = video_bul(entry)
        slug   = slug_olustur(item['baslik'])
        
        haber = {
            'id':         str(int(time.time() * 1000)) + str(len(yeni_haberler)),
            'baslik':     item['baslik'],
            'slug':       slug,
            'ozet':       item['ozet'],
            'icerik':     (f"<p>{item['ozet']}</p>\n" if item['ozet'] else '')
                          + f'<p><strong>Kaynak:</strong> <a href="{item["link"]}" target="_blank" rel="noopener">{kaynak["ad"]}</a> — Haberin tamamını okumak için tıklayın.</p>',
            'gorsel':     gorsel,
            'video_url':  video,
            'kategori':   kat,
            'kaynak':     kaynak['ad'],
            'kaynak_url': item['link'],
            'tarih':      item['tarih'],
            'durum':      'yayinda',
            'goruntulenme': 0,
            'begeni':     0,
            'begenmeme':  0,
            'onem_puani': puan,
            'one_cikan':  one_cikan,
            'slider':     slider_ekle,
            'son_dakika': son_dakika,
            'manset':     manset,
            'oto':        True,
            'guncelleme': datetime.now(timezone.utc).isoformat()
        }
        
        yeni_haberler.append(haber)
        log(f"  ✓ [{kat}{'★' if manset else ''}] {item['baslik'][:50]}")
    
    if groq:
        log(f"AI kullandı: {ai_kullandi} haber")
    
    if not yeni_haberler:
        log("Yeni haber bulunamadı.")
    else:
        haberler_data['haberler'] = yeni_haberler + mevcut
        
        if len(haberler_data['haberler']) > maks_toplam:
            haberler_data['haberler'] = haberler_data['haberler'][:maks_toplam]
            log(f"Toplam {maks_toplam} ile sınırlandı.")
        
        dosya_yaz(DATA / 'haberler.json', haberler_data)
        log(f"✓ {len(yeni_haberler)} haber eklendi. Toplam: {len(haberler_data['haberler'])}")
    
    # Son çekme zamanı güncelle
    ayarlar.setdefault('oto_haber', {})
    ayarlar['oto_haber']['son_cekme']   = datetime.now(timezone.utc).isoformat()
    ayarlar['oto_haber']['son_eklenen'] = len(yeni_haberler)
    ayarlar['oto_haber']['toplam_haber']= len(haberler_data.get('haberler', []))
    dosya_yaz(DATA / 'ayarlar.json', ayarlar)
    
    # Sitemap güncelle
    sitemap_guncelle(haberler_data.get('haberler', []))

    # Sahte yorum ekle (sadece yeni haberler için)
    if yeni_haberler and oto.get('sahte_yorum_aktif', True):
        try:
            from sahte_yorum import yorumlari_guncelle
            eklenen = yorumlari_guncelle(yeni_haberler, groq=groq)
            if eklenen:
                log(f"✓ {eklenen} sahte yorum eklendi")
        except Exception as e:
            log(f"Sahte yorum hatası: {e}")

    log("═" * 42)

def sitemap_guncelle(haberler):
    bugun = datetime.now().strftime('%Y-%m-%d')
    sitemap_data = {
        'guncelleme': datetime.now(timezone.utc).isoformat(),
        'toplam': len(haberler),
        'haberler': [
            {
                'slug': h.get('slug',''),
                'baslik': h.get('baslik',''),
                'tarih': h.get('tarih',''),
                'kategori': h.get('kategori',''),
                'gorsel': h.get('gorsel','')
            }
            for h in haberler[:300]
        ]
    }
    dosya_yaz(DATA / 'sitemap_haberler.json', sitemap_data)

    # XML sitemap
    xml_urls = []
    for h in haberler[:1000]:
        slug = h.get('slug','')
        tarih = h.get('tarih','')
        if not slug: continue
        try:
            tarih_str = datetime.fromisoformat(tarih.replace('Z','+00:00')).strftime('%Y-%m-%d')
        except:
            tarih_str = datetime.now().strftime('%Y-%m-%d')
        xml_urls.append(
            f'  <url><loc>https://gelhup.github.io/haber/index.html?slug={slug}</loc>'
            f'<lastmod>{tarih_str}</lastmod><changefreq>never</changefreq><priority>0.6</priority></url>'
        )

    xml = '<?xml version="1.0" encoding="UTF-8"?>\n'
    xml += '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
    xml += '  <url><loc>https://gelhup.github.io/</loc><changefreq>hourly</changefreq><priority>1.0</priority></url>\n'
    for url in xml_urls:
        xml += url + '\n'
    xml += '</urlset>'

    xml_path = BASE / 'sitemap.xml'
    with open(xml_path, 'w', encoding='utf-8') as f:
        f.write(xml)

    log(f"Sitemap güncellendi: {len(xml_urls)} haber URL")

    # Google'a ping at
    google_ping(len(xml_urls))

def google_ping(url_sayisi):
    """Google Search Console'a sitemap güncellemesini bildir"""
    sitemap_url = "https://gelhup.github.io/sitemap.xml"
    ping_url = f"https://www.google.com/ping?sitemap={urllib.parse.quote(sitemap_url)}"
    try:
        req = urllib.request.Request(ping_url, headers={'User-Agent': 'GelHupBot/1.0'})
        with urllib.request.urlopen(req, timeout=8, context=ctx) as r:
            log(f"Google ping OK ({r.status}) — {url_sayisi} URL bildirildi")
    except Exception as e:
        log(f"Google ping: {e}")

    # Bing'e de ping at
    bing_url = f"https://www.bing.com/ping?sitemap={urllib.parse.quote(sitemap_url)}"
    try:
        req2 = urllib.request.Request(bing_url, headers={'User-Agent': 'GelHupBot/1.0'})
        with urllib.request.urlopen(req2, timeout=8, context=ctx) as r:
            log(f"Bing ping OK ({r.status})")
    except Exception as e:
        log(f"Bing ping: {e}")

if __name__ == '__main__':
    main()
