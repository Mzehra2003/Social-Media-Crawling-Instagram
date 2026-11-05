# Setting up Module 1 — Business Discovery (official API)

How to get a working token for Meta's Instagram Graph API and connect it to the crawler.
These are the exact steps that worked on 2026-10-26 (Graph API **v26.0**). Meta renames buttons often, so look for the closest match.

**Time:** about 30 minutes, once.

---

## What you need first
| Item | Notes |
|---|---|
| A **Facebook account** | The person doing the setup |
| An **Instagram account switched to Business** | Instagram app → Settings → Account type and tools → Switch to professional account → **Business** |
| A **Facebook Page** | Can be empty. Instagram connects to a Page, not to a personal profile. |

> **Production:** company-owned accounts, and a separate Instagram account for the browser. See [PRODUCTION_ROADMAP.md § 1](../9-%20docs/4-%20PRODUCTION_ROADMAP.md#1-decisions-and-accounts-the-company).

---

## Step 1 — Create a Facebook Page and link Instagram
1. Facebook → **Menu → Pages → Create new Page**. Any name and category, skip the optional steps.
2. Link Instagram, either:
   - **Instagram app:** Profile → Edit profile → **Page** → Connect existing Page → pick the Page, or
   - **Facebook:** switch into the Page → **Settings → Linked accounts → Instagram → Connect account**.
3. Check: Instagram → Edit profile → **Page** shows the Page name.

## Step 2 — Create the Meta developer app
1. Go to **developers.facebook.com** and log in with the same Facebook account. Register as a developer if asked (phone verification).
2. **My Apps → Create app**, any name.
3. Make sure the app has the use case **"Manage messaging & content on Instagram"**. If it's missing, add it under **Use cases → Add use case**.

## Step 3 — Add the permissions to the app ⚠️ the step most likely to go wrong
1. App dashboard → **"Customize the Manage messaging & content on Instagram use case"**.
2. Choose **"API setup with Facebook login"**, **not** "API setup with Instagram login". Only the Facebook-login setup can do Business Discovery.
3. Click **"Add required content permissions"**. That adds `instagram_basic`, `pages_show_list`, `pages_read_engagement`, `business_management` (plus `instagram_content_publish`, which isn't needed).
4. Then, under **Permissions and features**, find **`instagram_manage_insights`** and click **Add**.
   - ❗ Not `instagram_business_manage_insights` (with "business"). That one belongs to the Instagram-login setup and does **not** work.
   - Without `instagram_manage_insights`, Business Discovery fails with **`(#10) Application does not have permission for this action`**.

The app can stay in **Development mode**: it only accesses the app owner's own accounts, so no App Review is needed.

## Step 4 — Generate the token (Graph API Explorer)
1. Open **developers.facebook.com/tools/explorer** (or **Tools → Graph API Explorer** from the developer site). Log in first, or it redirects to a login page.
2. Right panel:
   - **Meta App:** your app
   - **User or Page:** User Token
   - **Add a Permission:** `pages_show_list`, `pages_read_engagement`, `business_management` (under *Events Groups Pages*), and `instagram_basic`, `instagram_manage_insights` (under *Other*). If the Instagram ones don't appear, refresh the page after Step 3.
3. Click **Generate Access Token**. In the popup, select the **Page** and the **Instagram account**, then approve.

## Step 5 — Find the Instagram account ID
In the Explorer's query box:
```
me/accounts?fields=name,instagram_business_account
```
**Submit** → copy `instagram_business_account.id` (starts with `17841`).

## Step 6 — Test Business Discovery
```
<INSTAGRAM_ACCOUNT_ID>?fields=business_discovery.username(adcb){username,followers_count,media_count}
```
✅ Works if it returns ADCB's username and follower count.
❌ `(#10)` → go back to Step 3 (`instagram_manage_insights`).

## Step 7 — Make the token last 60 days
The Explorer's token expires in about 1 hour.
1. Copy the token (copy icon next to the Access Token box).
2. **developers.facebook.com/tools/debug/accesstoken** → paste → **Debug** → **Extend Access Token** → copy the **new** token.

## Step 8 — Connect it to the crawler
1. Create a file named `.env` in the `instagram/` folder (git ignores `.env`; never commit it).
2. Fill in:
   ```
   IG_ACCESS_TOKEN=<the extended token>
   IG_BUSINESS_ID=<the 17841... id>
   ```
3. Test from the repo root:
   ```
   python "instagram/4- module 1- Business Discovery/3- code/ig_graph_api.py" --check
   ```
   ✅ `Token works — connected as @<account>`
4. First real run on one bank:
   ```
   python "instagram/4- module 1- Business Discovery/3- code/ig_graph_api.py" adcb
   ```

---

## Token expiry and renewal
| Token type | Lasts | Renewal |
|---|---|---|
| Explorer token (Step 4) | ~1 hour | — |
| **Extended token (Step 7)**, used in the prototype | **60 days**. The crawler reports it 14 days before it expires. | Repeat Steps 4 and 7, replace `IG_ACCESS_TOKEN` in `.env` |
| **System user token** (recommended for production) | **Never expires** | None |

**When it expires:** `3- main.py` prints `🛑 Token problem`, Module 1 stops, and the browser collects everything until the token is replaced. No data is lost, but stories, posts and videos then all depend on the browser.

**Production — never-expiring token (system user):**
1. **business.facebook.com** → create a business portfolio → add the Page, the Instagram account and the app.
2. **Business settings → Users → System users → Add** (role Admin) → assign the Page, Instagram account and app.
3. **Generate token** → choose the app → expiry **Never** → the same 5 permissions → put it in `.env`.

---

## Errors seen during setup
| Error / symptom | Cause | Fix |
|---|---|---|
| Explorer link goes to a login page / looks broken | Not logged in to developers.facebook.com, or not registered as a developer | Log in, finish developer registration, open via **Tools → Graph API Explorer** |
| No Instagram permissions under *Add a Permission* (only WhatsApp) | Instagram use case not customised | Step 3 |
| `(#10) Application does not have permission for this action` | `instagram_manage_insights` missing | Step 3.4, then regenerate the token |
| `Facebook Login is currently unavailable for this app` | Temporary, while app settings update | Wait a few minutes and retry |
| `🛑 Token problem` in the crawler | Token expired or revoked | Renew (above) |
