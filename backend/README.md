# Bosancica OCR Backend

Laravel backend za lokalni Bosancica OCR radni tok.

## Standardno pokretanje

```bash
cd backend
php artisan serve
```

Backend sluzi React build iz `public/app` i API rute iz `routes/api.php`.

## Preporucena struktura podataka

- Izvorne knjige i PDF-ovi: `storage/app/private/books/{dokument}/source.pdf`
- Izvucene stranice rukopisa: `storage/app/private/manuscripts/{dokument}/pages/page_0001.png`
- OCR medjurezultati i segmentacija: `storage/app/private/generated/{dokument}/...`
- Ucitani korisnicki fajlovi: `storage/app/private/uploads/originals/...`
- Javne preview slicice za interfejs: `storage/app/public/uploads/previews/...`

Izvorni PDF-ovi, rukopisne stranice i OCR artefakti ne idu u `public/` ni u `resources/`. U `public/` ostaju samo fajlovi koji moraju biti direktno dostupni browseru.

## Prva priprema

Ako baza ili frontend jos nisu pripremljeni:

```bash
php artisan migrate
php artisan storage:link
cd ../frontend
npm install
npm run build
```

Podrazumijevana lokalna baza je MySQL/MariaDB baza `bosancica_ocr`.

## Korisne komande

- `php artisan documents:migrate-stored-paths --dry-run`
  - Prikazuje koje bi stare `stored_file_path` vrijednosti i legacy fajlovi bili prebačeni na `uploads/originals`.
- `php artisan documents:migrate-stored-paths`
  - Ažurira bazu i premješta legacy datoteke na Laravel `local` disk kada je MySQL dostupan.
