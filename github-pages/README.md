# iotOvenMonitor — GitHub Pages edition

A static, automatically connecting double-oven dashboard. It uses only Particle product Server-Sent Events (SSE). No login, backend, device-variable query, or browser credential storage. Requires the existing firmware that publishes private `oven-data` events in the v1 paired-temperature format.

## 1. Create a dedicated Particle product and minimum-scope API user

1. In https://console.particle.io/ select Products → New Product. Name it iotOvenMonitor and choose your actual original Photon hardware platform. Add only the oven Photon by its 24-character device ID. Keep your existing working firmware backed up and mark the device as a Development Device so it is not automatically updated to product firmware. Do not enable automatic device approval or deploy fleet firmware.
2. In that product's Team page choose Add API User. Name it OvenMonitor-PublicEvents.
3. Select only the scope `events:get`. Do NOT add devices.variable:get, any write scope, account/admin permissions, or use a regular user token. API user tokens are non-expiring and independently revocable; this one is product-wide (effectively one device only while the product contains only the oven Photon).
4. Copy the returned token directly into the local file below. Do not put a normal administrator token in that file.

References:
- https://docs.particle.io/getting-started/products/creating-a-product/
- https://docs.particle.io/getting-started/console/console/#add-api-user-team-product
- https://docs.particle.io/reference/cloud-apis/api/#api-users

## 2. Configure once

Edit `docs/config.json`, replacing all three placeholder values with:
- product_id: the new product's actual numerical ID or slug
- device_id: the oven Photon's 24-character device ID
- access_token: the new restricted **events:get-only** product API user token

This configuration will intentionally be PUBLIC, both in the repository and as a downloadable web resource. This app cannot verify token scopes. Verify the API user's permissions and product membership in the Particle Console before publishing. Anyone can copy this token and read all accessible events of the product, not only oven-data. No write operations are granted by the intended scope. Do not include other devices or sensitive messages in the product. Public clients could abuse connection/rate limits; revoke the API user if necessary. Revocation requires generating a replacement token and updating config.json. Deleting a token from Git does not revoke it or remove it from all copies. If GitHub blocks a credential publication, do not bypass its security policy; consider a server-side relay instead.

## 3. Test locally

From the directory containing docs/:

```sh
python3 -m http.server 8080 --bind 127.0.0.1 --directory docs
```

Open http://127.0.0.1:8080/. The dashboard automatically loads config.json and opens:
```
GET https://api.particle.io/v1/products/PRODUCT_ID/events/oven-data
Authorization: Bearer <events:get-only token>
```

No variable reads take place. No token is placed in the URL, stored in localStorage, or logged. The token is openly available in config.json. The client filters each event by its coreid and validates the paired measurements. Expect to wait for the next event, typically up to 120 seconds in cool/stable mode; an event contains a recent overlapping buffer. Use Demo for testing without a working Particle connection.

## 4. Publish

Create a GitHub repository named iotOvenMonitor (or use your existing one). Copy docs/ into the root of the repository. No firmware files are replaced or included in this package; keep your existing firmware project as-is. Optionally copy this README and the tests folder as well.

After confirming config.json contains ONLY the deliberately public events:get-only API user token:
```sh
git add docs/
git commit -m "Add public read-only oven monitor dashboard"
git push
```

In GitHub: repository Settings → Pages → Build and deployment → Source: Deploy from a branch → main (or your actual branch) → /docs → Save. Wait for the deployment and use the site URL shown under Pages, usually https://YOUR_USERNAME.github.io/iotOvenMonitor/.

No build process, actions secrets, NPM packages or extra services are necessary.

Reference: https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site

## 5. Behavior and limits

- Automatic SSE connection on page load; exponential backoff with jitter after transport failures; Reconnect and Disconnect controls.
- Existing adaptive sampling and publishing cadence unchanged (5, 30 or 120 seconds by mode).
- Latest temperature, faults, stale indicators, interactive history chart, CSV export, and Demo retained.
- LocalStorage retains historical readings per device only, up to seven days or 30,000 samples, subject to browser quota. History is not shared between browsers and does not accumulate when closed; the Photon buffer covers only recent data. A new browser waits for a fresh event.
- SSE viewers do not add device Data Operations for the same published event. The device continues to incur its regular publish operations whether or not the app is open.
- Particle Cloud must allow cross-origin streaming with the Authorization header. The app uses HTTPS and a restrictive Content Security Policy; live CORS and product token permissions must be verified with your actual account.
- This is an information-only monitor, not an oven control or safety system.

## Tests

```sh
node ../tests/github-pages_dashboard_test.js
```

The included mocked transport/DOM test runs the dashboard script and verifies config load, the exact product SSE URL, the authorization header, fragmented events, device filtering, deduplication, faults, no credential persistence and abort on disconnect. Tested with placeholder test data only; no live Particle credentials or real device were used, and no GitHub Pages deployment has been performed.
