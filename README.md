# Nemis tili kutubxona boti

Telegram bot: nemis tili darsliklari, kino, podcast va musiqalar kutubxonasi + kuchli qidiruv.

## Nimalar bor

**Qidiruv** (asosiy funksiya)
- Nom, **caption**, teglar, matn/subtitr va «So'zlar» ro'yxati ichidan qidiradi.
- `uber` → Über, `strasse` → Straße, `kuhlschrank` → Kühlschrank; o'zbekcha `o'`, `oʻ`, `o‘` farq qilmaydi.
- So'zning boshi (`kuhl`) va o'rtasi (`bahn` → Straßenbahn) bo'yicha ham topadi.
- Xato yozilsa «🔁 Shuni nazarda tutdingizmi?» tugmasi chiqadi.
- Natijani bo'lim bo'yicha filtrlash, sahifalash.
- Inline rejim: istalgan chatda `@bot_nomi so'z` — do'stga ulashish.

**Kutubxona**: bo'limlar (admin yangisini qo'sha oladi), daraja A1–C1 filtri, yangilar, mashhurlar, eng yuqori baholilar.

**Foydalanuvchi uchun** (Prufling bilan takrorlanmaydi: test, mock imtihon, lug'at daftari yo'q):
- ⭐ Saqlanganlar, 🕒 Oxirgi ko'rganlar, 1–5 baho
- 📃 Matn/subtitr va 🔤 Film/qo'shiq so'zlari (admin qo'shadi)
- 🎲 Darajaga mos tasodifiy tavsiya, 🎁 kunlik tavsiya (xabarnoma, o'chirib qo'yish mumkin)
- 🙋 So'rov (topilmagan kontentni so'rash; qo'shilganda xabar keladi)
- 📤 Taklif (foydalanuvchi fayl yuboradi, admin tasdiqlaydi)

**Admin**: fayl yuborish bilan kontent qo'shish, tahrirlash/o'chirish, kutayotganlar, so'rovlar, statistika
(**topilmagan qidiruvlar** — nima qo'shish kerakligini ko'rsatadi), hammaga xabar, kunlik zaxira nusxa, ombor kanal.

## Kontent qo'shish (admin)

Botga fayl (video/audio/PDF…) yuboring. Caption qoidasi:

```
Good Bye Lenin            <- birinchi qator = nom
#kino #B1 #ddr #komediya  <- #kino/#podcast/#musiqa/#darslik = bo'lim, #A1..#C1 = daraja, qolgani = teglar
Berlinlik oila haqida...  <- qolgani = tavsif (qidiruvda topiladi)
```

Bot qoralama kartochkasini beradi: bo'lim/darajani tugma bilan o'zgartiring, «✅ Nashr qilish» bosing.
`/autopublish on` — yuborilgan fayl darhol nashr bo'ladi. YouTube havolasi uchun matn ichida https://… yuboring.
Matn/subtitr: kartochkada «📃 Matn/subtitr» → `.txt` yoki `.srt` fayl yuboring (raqam va vaqtlar avtomatik olib tashlanadi).

**Ombor kanal (qulay usul):** shaxsiy kanal oching, botni admin qiling, kanal ID sini `STORAGE_CHANNEL_ID` ga yozing.
Kanalga tashlangan fayllar avtomatik qo'shiladi, kanalda caption'ni tahrirlasangiz botda ham yangilanadi.
Fayllar kanalda ham saqlanib qoladi — bot tokeni almashsa, qayta yuklash oson.

## Majburiy kanallar

Admin panel → **📢 Majburiy kanallar**: qo'shish, nomini o'zgartirish, vaqtincha to'xtatish, o'chirish, ko'rib chiqish.

- Bot kanalda **admin** bo'lsa, a'zolik haqiqatan tekshiriladi.
- Bot admin bo'lmasa (boshqa bot, referal havola, begona kanal, sayt), havola har kimga **bir marta** ko'rsatiladi va «Obuna bo'ldim» desa ishoniladi.
- Botni keyinroq admin qilsangiz, tekshiruv 5 daqiqa ichida o'zi yoqiladi.
- `REQUIRED_CHANNELS` faqat birinchi ishga tushishda o'qiladi.

## Zaxiradan tiklash

Har kuni 03:30 da adminga `nemis_bot_SANA.db` keladi (tagida foydalanuvchi va fayl soni yoziladi). Baza yo'qolsa,
shu faylni admin sifatida botga yuboring: foydalanuvchilar, fayllar, saqlanganlar, baholar, kanallar va sozlamalar tiklanadi.
Joriy ma'lumot o'chmaydi, takror yuborsangiz ham ikki marta qo'shilmaydi. Bot har ishga tushganda Volume bor-yo'qligini tekshiradi.

## Eski botdan ko'chirish

1. Eski xizmatni to'xtating va yangi xizmatga **eski botning** `BOT_TOKEN` ini yozing (fayllar faqat shu token bilan ochiladi).
2. Admin sifatida botga eski `bot_....db` zaxira faylini yuboring. Foydalanuvchilar, PDF'lar va saqlanganlar ko'chadi.
3. Qayta yuborsangiz ham takrorlanmaydi. `.db` faylni GitHub'ga yuklamang: unda foydalanuvchilar ma'lumoti bor.

## Railway'ga joylash

1. Kodni GitHub'ga yuklang (`.env` ni yuklamang).
2. Railway → New Project → Deploy from GitHub repo.
3. **Variables**: `BOT_TOKEN`, `ADMIN_IDS` (o'zingizning Telegram ID, vergul bilan bir nechta), kerak bo'lsa `REQUIRED_CHANNELS`, `STORAGE_CHANNEL_ID`.
4. **Volume qo'shing** (Service → Settings → Volumes), mount path: `/data`. Bu juda muhim: Volume bo'lmasa SQLite baza har deployda o'chib ketadi.
   Bot Volume'ni o'zi topadi va bazani uning ichiga yozadi. Volume ulanmagan bo'lsa, ishga tushganda adminni ogohlantiradi.
5. Service turi: worker (web port kerak emas). `Procfile` va `railway.json` tayyor.
6. BotFather'da: `/setinline` ni yoqing (inline qidiruv uchun). Buyruqlar ro'yxatini bot o'zi o'rnatadi.

Muhim eslatmalar:
- Fayllar Telegram serverida turadi, botda faqat `file_id` saqlanadi. Shuning uchun bot **bir xil token** bilan ishlashi kerak.
- Bot 20 MB dan katta faylni yuklab ola olmaydi, lekin foydalanuvchi/admin yuborgan faylni `file_id` orqali qayta yubora oladi (2 GB gacha).
- Zaxira nusxa har kuni 03:30 da (Toshkent) adminlarga yuboriladi; `/admin → 💾 Bazani olish` ham bor.

## Fayllar

```
main.py          ishga tushirish
config.py        sozlamalar (env)
database.py      SQLite + FTS5 qidiruv
textsearch.py    matnni normallashtirish (ä→a, ß→ss, ...)
parsing.py       caption/fayl tahlili
keyboards.py     tugmalar
services.py      fayl yuborish, ommaviy yuborish
subscription.py  majburiy kanallar va havolalar
importer.py      eski bot bazasini ko'chirish
restore.py       o'z zaxirasidan tiklash
middlewares.py   foydalanuvchi + majburiy obuna
scheduler.py     kunlik tavsiya, zaxira
handlers/        menu, library, search, inline, requests, admin, required, channel
tests/           test_core.py, test_flow.py (tarmoqsiz sinov)
```

Sinov: `python tests/test_core.py` va `python tests/test_flow.py`.
