# Bosancica OCR Frontend

React interfejs za lokalni Bosancica OCR radni tok. Produkcijski build ide direktno u `backend/public/app`, tako da Laravel moze posluziti kompletnu aplikaciju kroz `php artisan serve`.

## Standardni nacin rada

```bash
cd backend
php artisan serve
```

Ako React build jos nije napravljen:

```bash
cd frontend
npm install
npm run build
```

Ako zelis da Laravel stranica i dalje radi preko `php artisan serve`, a da se frontend automatski ponovo gradi nakon svake izmjene:

```bash
cd frontend
npm run watch
```

Ovaj rezim ne otvara poseban Vite prozor, nego stalno upisuje novi build u `backend/public/app`. Nakon promjene osvjezi stranicu u browseru.

## Opcioni razvojni rezim

```bash
cd frontend
npm run dev
```

Vite stranicu otvori na `http://127.0.0.1:5173/app/`, a `api` i `storage` zahtjevi i dalje idu prema Laravel backendu na `http://127.0.0.1:8000`.
