# Redline Motor WhatsApp asistanı

Coolify üzerinde bağımsız çalışan bir WhatsApp Cloud API botu. OpenAI Responses
API ile `gpt-6-luna` kullanır; kendini “Merhaba, Redline Motor asistanıyım.” diye
tanıtır. Sistem promptu yalnızca Redline Motor ile ilgili sorulara yanıt vermesini,
diğer konularda “Yalnızca Redline Motor ile ilgili sorularınıza yardımcı olabilirim.”
demesini ister. Konu sınırı model talimatıyla uygulanır. Doğrulanmış şirket, fiyat,
stok veya adres bilgileri sağlanmadan bunları uydurmaz; işlem yaptığını iddia etmez.

## Yerel hazırlık ve test

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env
.venv/bin/python -m pytest -q
```

`.env` dosyasını kendi değerlerinizle doldurun. Anahtarlar, gerçek telefon numaraları
ve yerel dağıtım bilgileri Git'e eklenmez. Bu repo degens-ai veya AWS servislerine
bağımlı değildir.

## Coolify dağıtımı

```sh
.venv/bin/python -m whatsapp_bot.deploy
```

Dağıtım aracı `.env` üzerinden sunucu ve proje ayarlarını okur; yalnızca açıkça
listelenen bot değişkenlerini Coolify çalışma zamanına aktarır. Mevcut uygulamayı
UUID ile bulur, panelde değiştirilmiş adını ve `/data` depolamasını korur.
Kayıtlı uygulama bulunamazsa ikinci bir uygulama oluşturmaz. Yerel dağıtım durumu
`whatsapp_bot/deployment.local.json` içinde tutulur ve Git'e eklenmez.

Alternatif Git/Dockerfile kurulumu: build context `/whatsapp_bot`, Dockerfile
`/Dockerfile`, iç port `8080`, kalıcı depolama hedefi `/data`. Tek uygulama örneği
ve tek Gunicorn worker kullanın. Panelin HTTP healthcheck ayarını kapalı bırakın;
Dockerfile içindeki Python tabanlı HEALTHCHECK kullanılır.

Mevcut uygulama önceki bağımsız Dockerfile yöntemiyle çalışmaya devam edebilir;
bu repoya taşıma kaynak kodu otomatik olarak Git tabanlı dağıtıma dönüştürmez.
Değişiklikleri yayımlamak için yukarıdaki dağıtım komutunu çalıştırın.

## Meta bağlantısı

1. Meta App settings → Basic → App Secret değerini `WHATSAPP_APP_SECRET` olarak ekleyin.
2. Uygun WhatsApp erişim anahtarını `WHATSAPP_ACCESS_TOKEN` olarak ekleyin. Kullanıcı
   anahtarlarının süreleri dolabilir; Meta'nın bildirdiği tarihten önce yenileyin.
3. Webhook Callback URL: `BOT_DOMAIN` değerinin sonuna `/webhook` ekleyin.
4. Meta Verify token alanına `.env` içindeki `WHATSAPP_VERIFY_TOKEN` değerini girin.
5. `messages` alanına abone olun ve uygulamayı ilgili WhatsApp hesabına bağlayın.
6. Test alıcılarını Meta panelinde doğrulayın; aynı numaraları virgülle ayırarak
   `WHATSAPP_ALLOWED_SENDERS` içine ekleyin. Bot şimdilik izinli numaraları yanıtlar.

## Davranış ve depolama

- `/healthz`: süreç, worker ve SQLite kontrolü.
- `/readyz`: gerekli ayarların mevcut olup olmadığı; sağlayıcı yetkisini test etmez.
- `/webhook`: Meta doğrulaması ve imzalı mesaj alımı; imzasız bildirimler reddedilir.
- Metin dışındaki içerikler ve teslim durumları model yanıtı oluşturmaz.
- SQLite mesajları diske kaydeder; model ve gönderim arka planda çalışır.
- Son 24 saatin en fazla 10 sohbet turu modele gönderilir; `store=false` kullanılır.
- Yedi günden eski yerel kayıtlar silinir. Kalıcı depolama ayrıca yedeklenmelidir.
- Model hataları üç kez denenir. Belirsiz gönderimler çift cevap oluşturmamak için
  `uncertain` olarak bırakılır ve elle incelenmelidir.
- Önceki Motored sohbet kayıtları korunur; Redline Motor yanıtlarına geçmiş olarak
  verilmez. SQLite dosya adı mevcut kurulumlarla uyumluluk için korunmuştur.
