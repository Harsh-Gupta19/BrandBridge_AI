# POC Testing Checklist

## 1. Start FastAPI

```powershell
cd C:\BrandBridgeAI\BrandBridge_AI\backend
uvicorn app.main:app --reload --port 8000
```

Open:

```text
http://localhost:8000/docs
```

Confirm the `social-oauth` routes appear.

## 2. Open the UI

```text
http://localhost:8000/api/v1/integrations/social/ui
```

You should see three independent cards:

- YouTube — Public lookup + Connect with Google
- Instagram — Public lookup + Connect with Meta
- Bluesky — Public lookup + Connect with Bluesky

## 3. YouTube

Enter a handle or channel URL.

- Public lookup should return the channel information.
- Connect with Google should open the Google OAuth authorization page.
- After authorization, the callback verifies the selected channel and writes combined data.

## 4. Instagram

Enter the Professional Instagram handle.

- Public lookup returns an explicit `not_available` result under the current Instagram Login setup.
- Connect with Meta opens the Meta OAuth authorization page.

For the current local tunnel, configure the exact callback URI:

```text
https://YOUR-NGROK-HOST/api/v1/integrations/instagram/callback
```

## 5. Bluesky

Enter a handle such as `creator.bsky.social`.

- Public lookup calls the public Bluesky profile API.
- Connect opens the public profile in a new tab.

No OAuth is used for Bluesky in this POC.
