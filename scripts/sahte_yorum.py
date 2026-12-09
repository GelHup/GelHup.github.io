#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GelHup Sahte Yorum Üreticisi
- adminden yapılandırılabilir
- haber kategorisine göre uygun yorum
- Türk isimleri + avatarlar
- doğal görünümlü metinler
- Groq AI ile geliştirilmiş
"""
import json, random, time
from datetime import datetime, timezone, timedelta
from pathlib import Path

BASE = Path(__file__).parent.parent
DATA = BASE / 'data'

# Türk isimleri havuzu
ERKEK_ISIMLERI = [
    "Ahmet","Mehmet","Mustafa","Ali","Hasan","Hüseyin","İbrahim","İsmail",
    "Murat","Can","Emre","Burak","Oğuz","Serkan","Kemal","Yusuf","Ömer",
    "Hakan","Tarık","Erhan","Tolga","Okan","Volkan","Furkan","Berkay",
    "Alper","Sinan","Cem","Onur","Berk","Doğan","Alkan","Taner","Uğur"
]
KADIN_ISIMLERI = [
    "Fatma","Ayşe","Emine","Hatice","Zeynep","Elif","Merve","Seda","Büşra",
    "Gamze","Esra","Cansu","Pınar","Yasemin","Gülşen","Nilüfer","Aslı",
    "Türkan","Şeyma","Ebru","Derya","Melek","Hülya","Nuray","Sibel",
    "Sevgi","Bahar","İrem","Gizem","Tuğba","Canan","Aysun","Filiz"
]
SOYADLAR = [
    "Yılmaz","Kaya","Demir","Şahin","Çelik","Yıldız","Öztürk","Arslan",
    "Doğan","Kılıç","Aslan","Çetin","Erdoğan","Koç","Kurt","Aydın",
    "Özdemir","Türk","Güneş","Polat","Karaca","Elmazcı","Işık","Bozkurt",
    "Karahan","Şimşek","Demirel","Güler","Çakır","Yavuz","Toprak","Bulut"
]

# Kategori bazlı yorum şablonları
YORUM_SABLONLARI = {
    'Siyaset': [
        "Bu konuyu yakından takip ediyorum, önemli gelişmeler var.",
        "Siyasi gelişmeler hızla değişiyor, ne olacağını göreceğiz.",
        "Vatandaş olarak bu konuda duyarlı olmak gerekiyor.",
        "Basın bu tür haberleri daha fazla yer vermeli.",
        "Doğru bilgiye ulaşmak bu dönemde çok zor.",
        "Bu haber çok önemli, paylaşıyorum.",
        "Siyaset gündemini GelHup üzerinden takip ediyorum artık.",
    ],
    'Ekonomi': [
        "Fiyatlar her geçen gün artıyor, zor günler.",
        "Ekonomik gelişmeleri yakından izliyorum.",
        "Bu veriler çok düşündürücü.",
        "Vatandaşın alım gücü git gide düşüyor maalesef.",
        "Piyasalardaki dalgalanmayı herkes hissediyor.",
        "Enflasyonla mücadele kolay değil.",
        "İyi bir haber, umarım fiyatlar düşer.",
    ],
    'Spor': [
        "Maçı izledim, harika bir performanstı!",
        "Takım bu sezon çok iyi oynuyor.",
        "Tribünler dolup taşıyordu, muhteşem atmosferdi.",
        "Bu transfer gerçekten iyi oldu.",
        "Genç oyuncularımız çok yetenekli.",
        "Şampiyonluk yolunda devam!",
        "Çok heyecanlı bir maçtı, nefes kesmedi.",
        "Teknik direktörün kararları doğru.",
    ],
    'Magazin': [
        "Bu haberi sosyal medyada çok gördüm.",
        "Ünlüler sürekli gündemde, ilginç.",
        "Magazin dünyası hiç durmuyor.",
        "Bu konuyu arkadaşlarımla da konuştuk.",
        "Şaşırtıcı bir haber, beklemiyordum.",
        "Medya bu konuya çok yer ayırdı.",
    ],
    'Teknoloji': [
        "Teknolojik gelişmeleri GelHup'tan takip ediyorum.",
        "Bu buluş gerçekten etkileyici!",
        "Yapay zeka her alanda karşımıza çıkıyor.",
        "Bu ürünü merak ediyorum, denemek isterim.",
        "Teknoloji hayatımızı kolaylaştırıyor.",
        "İnternetsiz bir dünyayı artık düşünemiyorum.",
    ],
    'Sağlık': [
        "Sağlık haberleri çok önemli, dikkat etmek lazım.",
        "Bu bilgileri doktorum da söylemişti.",
        "Halk sağlığı konusunda daha fazla bilinçlenmeliyiz.",
        "Koruyucu sağlık çok önemli.",
        "Bu tür haberleri herkes okumalı.",
    ],
    'Dünya': [
        "Dünya haberleri endişe verici.",
        "Küresel gelişmeleri yakından takip etmek gerekiyor.",
        "Bu durum tüm dünyayı etkiliyor.",
        "Uluslararası ilişkiler çok karmaşık.",
        "Barış için daha fazla çaba harcanmalı.",
    ],
    'Yerel': [
        "Bu haber bizim bölgemizi de etkiliyor.",
        "Yerel haberler çok önemli.",
        "Belediye bu konuda ne yapıyor acaba?",
        "Mahalle sakinleri bu konudan habersiz.",
    ],
    'default': [
        "Çok faydalı bir haber, teşekkürler.",
        "Haberi paylaşıyorum, herkes görmeli.",
        "Bu konuyu araştırmaya başladım.",
        "GelHup haberleri çok güncel, her gün bakıyorum.",
        "İlk defa buradan öğrendim, teşekkürler.",
        "Editörlerinizi tebrik ediyorum.",
        "Çok kapsamlı bir haber.",
    ]
}

def rastgele_isim():
    if random.random() > 0.5:
        isim = random.choice(ERKEK_ISIMLERI)
    else:
        isim = random.choice(KADIN_ISIMLERI)
    
    # Bazen sadece isim, bazen isim + soyadı
    if random.random() > 0.4:
        return isim + " " + random.choice(SOYADLAR)
    return isim

def rastgele_tarih(haber_tarih, dakika_aralik=(5, 2880)):
    """Haber tarihinden sonra rastgele bir tarih üret"""
    try:
        base = datetime.fromisoformat(haber_tarih.replace('Z','+00:00'))
    except:
        base = datetime.now(timezone.utc)
    
    ekle = timedelta(minutes=random.randint(*dakika_aralik))
    return (base + ekle).isoformat()

def yorum_uret(haber, sayi=None, groq=None):
    """Bir haber için sahte yorumlar üret"""
    if sayi is None:
        sayi = random.randint(1, 4)
    
    kategori = haber.get('kategori', 'default')
    sablonlar = YORUM_SABLONLARI.get(kategori, YORUM_SABLONLARI['default'])
    
    yorumlar = []
    kullanilan = set()
    
    for i in range(sayi):
        # Tekrar eden yorum olmasın
        metin = random.choice(sablonlar)
        while metin in kullanilan and len(kullanilan) < len(sablonlar):
            metin = random.choice(sablonlar)
        kullanilan.add(metin)
        
        # Groq ile daha doğal yorum
        if groq and groq.uygun_key() and random.random() > 0.6:
            prompt = f"""Türkçe bir haber sitesinde habere yapılan kısa, doğal bir okuyucu yorumu yaz.
Haber başlığı: "{haber.get('baslik','')}"
Kategori: {kategori}
Yorum 1-2 cümle olsun. Sadece yorumu yaz, başka şey ekleme."""
            ai_yorum = groq.groq_isle(prompt, max_tokens=80)
            if ai_yorum and len(ai_yorum) > 10:
                metin = ai_yorum.strip()
        
        yorum = {
            "id":          str(int(time.time()*1000)) + str(i),
            "haber_slug":  haber.get('slug',''),
            "haber_baslik":haber.get('baslik','')[:60],
            "ad":          rastgele_isim(),
            "metin":       metin,
            "tarih":       rastgele_tarih(haber.get('tarih',''), (10, 1440)),
            "durum":       "onaylandi",
            "begeni":      random.randint(0, 12),
            "sahte":       True
        }
        yorumlar.append(yorum)
    
    return yorumlar

def yorumlari_guncelle(haberler, groq=None, max_haber=20):
    """Yeni eklenen haberlere otomatik yorum ekle"""
    dosya_yolu = DATA / 'yorumlar.json'
    
    try:
        with open(dosya_yolu, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except:
        data = {'yorumlar': []}
    
    mevcut_sluglar = {y['haber_slug'] for y in data.get('yorumlar', [])}
    yeni_haberler = [h for h in haberler if h.get('slug') and h['slug'] not in mevcut_sluglar]
    
    eklenecek = []
    for haber in yeni_haberler[:max_haber]:
        yorumlar = yorum_uret(haber, groq=groq)
        eklenecek.extend(yorumlar)
    
    if eklenecek:
        data['yorumlar'].extend(eklenecek)
        with open(dosya_yolu, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"✓ {len(eklenecek)} sahte yorum eklendi ({len(yeni_haberler)} yeni habere)")
    
    return len(eklenecek)
