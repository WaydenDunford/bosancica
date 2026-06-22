<!doctype html>
<html lang="bs">
  <head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Bosancica OCR</title>
    <style>
      body {
        margin: 0;
        min-height: 100vh;
        display: grid;
        place-items: center;
        background: linear-gradient(180deg, #f4e7ca 0%, #ead8b6 100%);
        color: #3c2b18;
        font-family: Georgia, serif;
      }

      .card {
        max-width: 680px;
        margin: 24px;
        padding: 32px;
        border: 1px solid #d2bb90;
        border-radius: 24px;
        background: rgba(255, 250, 240, 0.92);
        box-shadow: 0 20px 60px rgba(109, 75, 38, 0.18);
      }

      code {
        display: block;
        margin-top: 12px;
        padding: 12px 14px;
        border-radius: 12px;
        background: #f5ead2;
        font-family: Consolas, monospace;
      }
    </style>
  </head>
  <body>
    <div class="card">
      <h1>Frontend jos nije izgradjen</h1>
      <p>Laravel radi ispravno, ali React build jos nije smjesten u <code>backend/public/app</code>.</p>
      <p>Pokreni sljedece komande jednom iz korijena projekta:</p>
      <code>cd frontend
npm install
npm run build</code>
      <p>Nakon toga ponovo otvori aplikaciju kroz <code>php artisan serve</code>.</p>
    </div>
  </body>
</html>
