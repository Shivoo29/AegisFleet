# Migrate the database to Neon

Render is retiring the free `aegisfleet-db` on **2026-12-10** (it is suspended, then
deleted after a grace period). Neon is plain Postgres, so the code change is small:
a connection string plus a few pool settings that are already in `backend/app/db.py`.

```
Render web service ──TLS──▶ Neon Postgres (pooled endpoint)
        ▲
        └── PayPal webhooks (unchanged)
```

## 1. Create the Neon project

1. https://console.neon.tech → **New Project**.
2. Name `aegisfleet`, pick the region closest to your Render service (Singapore →
   AWS `ap-southeast-1`).
3. On the project dashboard click **Connect** and copy the **Pooled connection**
   string (its host ends in `-pooler.<region>.aws.neon.tech`). It looks like:

   ```
   postgresql://aegis:<password>@ep-cool-name-123456-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require
   ```

   You can keep Neon's default database name (`neondb`) — the app does not care.
4. Keep this string secret. Do not commit it.

## 2. Copy the data out of Render

1. Render dashboard → **aegisfleet-db** → **Connect** → copy the **External
   Database URL** (not the internal one).
2. From the repo root:

   ```bash
   SOURCE_DATABASE_URL='<Render external URL>' \
   NEON_DATABASE_URL='<Neon pooled URL>' \
   ./scripts/migrate_to_neon.sh
   ```

   The script dumps to `backups/` (git-ignored), restores with `--no-owner
   --no-privileges`, and compares row counts for every table. It refuses to write
   into a database that already has tables unless you set
   `RESTORE_INTO_NONEMPTY=1`.

   DDL is restored through Neon's **direct** endpoint (the script removes `-pooler`
   from the host), because PgBouncer transaction pooling is not meant for
   `pg_restore`. The app itself uses the pooled URL. If your host does not fit that
   pattern, pass `NEON_DIRECT_DATABASE_URL` as well.

No data worth keeping? Skip the dump: the app runs `schema.sql` on boot, so a
fresh Neon database gets the schema automatically.

## 3. Point Render at Neon

Render dashboard → **aegisfleet** → **Environment**:

```
DATABASE_URL = <Neon pooled connection string>
```

`render.yaml` now declares `DATABASE_URL` as `sync: false` and no longer creates a
Render database, so a blueprint sync will ask you for the value instead of
overwriting it. Then **Manual Deploy → Deploy latest commit**.

## 4. Verify

1. `https://aegisfleet.solvor.co.in/healthz` → `{"ok":true}`.
2. Open the console and let the demo run once; confirm the Proof Ledger still
   verifies (the hash chain was copied, not rebuilt).
3. `psql "$NEON_DATABASE_URL" -c 'select count(*) from ledger;'` matches Render.
4. Leave the old Render database alone until you are happy. Rolling back is just
   putting the old Render URL back in `DATABASE_URL` while it still exists.

## Why the code changed

| File | Change |
|---|---|
| `backend/app/config.py` | Accepts `postgres://` URLs (Render style) and adds `sslmode=require` for any non-local host. |
| `backend/app/db.py` | Detects Neon's `-pooler` host and disables psycopg prepared statements (PgBouncer transaction mode cannot keep them). Pool holds no idle connections and re-checks connections, so Neon's free-tier suspend/resume does not throw "connection closed". |
| `render.yaml` | No longer provisions `aegisfleet-db`; `DATABASE_URL` comes from the dashboard. |
| `.env.example` | Documents the Neon URL. |

## Notes

- Neon's free tier suspends compute after ~5 minutes idle. The next request wakes it
  (roughly half a second); connection pooling is configured for that, so no action
  is needed.
- Use the **pooled** URL in production, not the direct one. The app also works with
  the direct URL, but the pooled endpoint is what keeps you inside Neon's connection
  limit.
- Local development is unchanged: `docker compose up -d db` and the default
  `postgresql://aegis:aegis@localhost:5432/aegis` still work.
