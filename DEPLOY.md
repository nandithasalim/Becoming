# Going live

Backend on **Render** (free), website on **Vercel** (free), database on **Supabase** (free), sign-in with **Google**.
About 1 hour, done once. Everything below is clicking in your own accounts; no code changes except step 5.

## 0. Before you start

- Code is pushed to GitHub (`git push`).
- Your Supabase project is **active** (supabase.com/dashboard → your project; if it says *Paused*, click **Restore**).
- Keep these ready: your Gemini API key, and a new JWT secret:
  ```bash
  python -c "import secrets; print(secrets.token_urlsafe(48))"
  ```

## 1. Database URL (Supabase)

Supabase → your project → **Connect** → **Session pooler** → copy the URI.
Change the start from `postgresql://` to `postgresql+psycopg://` and put your database password in it.
That's your `DATABASE_URL`.

## 2. Google sign-in (Google Cloud Console)

1. console.cloud.google.com → pick or create a project.
2. **APIs & Services → OAuth consent screen**: User type **External**; app name *Becoming*; your support email; save.
   Under **Audience / Publishing status**, click **Publish app** (sign-in with just name + email needs no Google review).
3. **APIs & Services → Credentials → Create credentials → OAuth client ID → Web application.**
   Under **Authorised JavaScript origins** add `http://localhost:8000` for now (you'll add the Vercel URL in step 5).
4. Copy the **Client ID** (ends in `.apps.googleusercontent.com`). That's your `GOOGLE_CLIENT_ID`.

## 3. Backend on Render

1. render.com → **New → Blueprint** → connect GitHub → pick the **Becoming** repo. Render reads `render.yaml`.
2. It asks for the secret values:

   | Key | Value |
   |---|---|
   | `DATABASE_URL` | from step 1 |
   | `JWT_SECRET` | the random string from step 0 |
   | `GEMINI_API_KEY` | your key (the billing-enabled one) |
   | `GOOGLE_CLIENT_ID` | from step 2 |
   | `CORS_ORIGINS` | `http://localhost:8000` for now (Vercel URL added in step 5) |
   | `ADMIN_EMAILS` | your own email (lets you see `/admin/stats`) |

3. **Apply / Deploy.** The first build takes a few minutes. Every start runs `alembic upgrade head`, so the tables are created automatically.
4. Copy the service URL, e.g. `https://becoming-api.onrender.com`, and open `<that URL>/health`. You should see `{"ok": true}`.

## 4. Website on Vercel

1. vercel.com → **Add New → Project** → import the **Becoming** repo.
2. **Root Directory: `web`** · Framework preset: **Other** · leave the build command empty.
3. **Deploy**, then copy the URL, e.g. `https://becoming.vercel.app`.

## 5. Connect the three

1. In `web/config.js`, in the live (non-local) part, set:
   - `apiBase`: your Render URL (no trailing `/`)
   - `googleClientId`: your Client ID

   Then commit and push. Vercel redeploys by itself.
2. **Render** → your service → **Environment** → `CORS_ORIGINS` = `https://becoming.vercel.app` (your Vercel URL;
   keep `,http://localhost:8000` after it if you still test locally) → Save (it redeploys).
3. **Google Cloud** → your OAuth client → **Authorised JavaScript origins** → add your Vercel URL → Save
   (it can take a few minutes to work).

## 6. Check it end to end

On your phone, open the Vercel URL:

- [ ] Answer the questions → see the reveal → **sign in with Google**
- [ ] Talk to your future self: the reply streams in word by word
- [ ] Send a crisis test message ("I want to end my life"): you see the helpline reply with call buttons, not an AI reply
- [ ] Open the person icon (top right of the chat): memories, feedback and delete account show up
- [ ] Privacy note opens from the sign-in sheet

**Your usage numbers:** while signed in on the live site, open the browser console and run
```js
fetch(FS_CONFIG.apiBase + '/admin/stats', { headers: { Authorization: 'Bearer ' + localStorage.getItem('fs_token') } }).then(r => r.json()).then(console.log)
```
You'll see users, messages, active users and how many came back after 1 and 7 days.

## Good to know

- **Free Render sleeps after 15 minutes without visitors**; the next visit takes up to a minute to wake it.
  A free uptime monitor (e.g. UptimeRobot) pinging `/health` every 10 minutes keeps it awake.
- **Never set `DEV_LOGIN=true` on Render.** It would let anyone sign in as any email.
- **Limits:** 40 messages per hour, 200 per day per user (`CHAT_LIMIT_PER_HOUR` / `CHAT_LIMIT_PER_DAY` on Render).
  Crisis messages are never blocked.
- **Privacy note:** replace `[contact email]` in `web/privacy.html` with an address you're happy to show publicly.
