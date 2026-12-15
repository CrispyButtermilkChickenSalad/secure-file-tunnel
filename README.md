# Layer

A private, single-user file hub for moving files between computers. Create projects and groups, upload and download any file type, and preview STL, OBJ, and 3MF models in the browser. Files are stored on your server, not sent to a third-party preview service.

GitHub Pages can host the **interface**, not the server or your files. The Pages interface requires your own separately hosted HTTPS server; it cannot provide file transfers by itself.

## Organizing and finding files

**All files** shows the entire library, including files without a project. Upload from that view or **No project** to add files without a project; upload from a project to place files there. Choose **Edit / move** on a file to change its project or group, remove it from either, or add tags, a brand, and a status. Tags are comma-separated; brands and statuses are free text.

Search across filenames and metadata or combine the tag, brand, status, group, and inclusive upload-date filters. Project navigation limits results to the selected project. Dates use the viewing device's local time zone.

Existing databases are migrated automatically when the server starts. Back up the database **and** uploaded files before upgrading, and upgrade the server before publishing the new interface.

## Review locally

Install Python 3.10+ and run:

```powershell
python -m pip install -r requirements.txt
python app.py hash-password
```

Choose a strong password of at least 16 characters, and copy the resulting hash. Then, in the same PowerShell window:

```powershell
$env:PASSWORD_HASH = 'paste-the-complete-hash-here'
$env:SECRET_KEY = python -c "import secrets; print(secrets.token_hex(32))"
$env:INSECURE_LOCAL_HTTP = '1'
python app.py
```

Open `http://127.0.0.1:8000` on that computer. This local-only mode disables secure cookies; **never expose it to the internet**. Local data is kept in `data/`.

## Internet deployment

You need a server with Docker and Docker Compose, a domain pointing to its public IP, and TCP ports 80 and 443 forwarded through the firewall/router to the server. Caddy obtains and renews an HTTPS certificate. Without a domain, public DNS and reachable ports, this configuration will not provide internet access.

1. Copy the project onto the server. Build the image with `docker build -t layer .`.
2. Run `docker run --rm -it --entrypoint python layer app.py hash-password` and save the complete result. Generate a separate secret with `python -c "import secrets; print(secrets.token_hex(32))"` on a trusted machine.
3. Create a private `.env` file next to `compose.yaml` (restrict it to your administrator account):

   ```dotenv
   DOMAIN=files.example.com
   SECRET_KEY=replace-with-your-generated-secret
   PASSWORD_HASH='paste-the-complete-password-hash-here'
   MAX_UPLOAD_MB=1024
   ```

   Keep the single quotes around the hash: it contains `$` characters. Never commit or share `.env`. Use a unique random secret of at least 32 characters and a strong, unique password.
4. Run `docker compose up -d --build` and visit `https://files.example.com`. Check that your browser shows a valid certificate and that HTTP redirects to HTTPS before uploading anything.

Only Caddy publishes ports; the application must not be published directly. Keep Docker, the host and this application updated. Back up the `app_data` Docker volume and your `.env` securely; the volume contains both the database and uploaded files. Restoring only one of them will not restore the library. Replacing `SECRET_KEY` signs out existing sessions. Changing the password hash does **not** invalidate existing sessions: rotate the secret as well.

## GitHub Pages interface

After you have reviewed and chosen to publish the repository:

1. In GitHub repository **Settings → Pages**, choose **Deploy from a branch** and select the branch containing this app with `/ (root)`, or choose **GitHub Actions** and run the included workflow from `main`. Pages is public: never put credentials or files in the repository.
2. Set `PAGES_ORIGIN=https://YOUR-USERNAME.github.io` in the server's private `.env`, using the actual Pages **origin only**, without the repository path or a trailing slash. Restart with `docker compose up -d`. This is an exact allowlist: do not use someone else's Pages origin. Only the standard `github.io` domain is supported by this interface.
3. Open the published Pages URL, enter the HTTPS address of your server (for example `https://files.example.com`), and sign in. The server must be reachable over the internet and have a valid certificate.

The Pages login keeps a bearer token in browser memory until sign-out, tab closure, or its 12-hour expiry. Downloads use a single-use link valid for 60 seconds; treat it as a secret. The server allows cross-origin requests only from the configured Pages origin. GitHub Pages sites under the same `USERNAME.github.io` share an origin, so only enable this for an account whose published sites you trust. GitHub Pages and the GitHub account controlling it become part of your security boundary. Do not enter your password into an untrusted copy of the interface. Rotate `SECRET_KEY` to revoke all Pages tokens as well as server sessions.

See the [wiki](https://github.com/CrispyButtermilkChickenSalad/secure-file-tunnel/wiki) for usage and security guidance. Its source is also kept in `wiki/Home.md`; GitHub stores the live wiki separately.

## Security and limits

- One shared password grants full access to the entire library, including deletion. This is not a multi-user permission system. There are no public sharing links.
- HTTPS protects transfers, but files and metadata are **not encrypted at rest**. Use encrypted server storage and encrypted backups. Server administrators can access the files.
- Sign-in is limited to eight failed attempts per 15 minutes across the whole service, including across workers. An attacker can temporarily prevent sign-in; use a VPN or an additional trusted access layer if this is unacceptable. Server-hosted sessions expire after 12 hours of inactivity; Pages sessions expire after 12 hours. Signing out revokes the current Pages token or clears that browser's server session; rotate `SECRET_KEY` to revoke server sessions.
- Uploads default to 1024 MiB **including multipart overhead**; increase `MAX_UPLOAD_MB` if needed and ensure adequate disk space. Uploads are stored on the server and may temporarily use extra disk space during transfer. Names are sanitized, and unsupported formats are stored and downloaded without preview.
- STL, OBJ and 3MF previews run locally in your browser and are limited to files up to 30 MiB. Complex or malicious files, especially compressed 3MF files, can still exhaust browser memory; preview only files you trust. OBJ materials and textures that refer to separate files are not loaded. Dimensions are model units and are not a printability check.
- This is a self-hosted application, not an independently audited security product. It has no malware scanning, end-to-end encryption, multi-factor authentication, account recovery, quotas, or automated backups. Use a private VPN or additional identity-aware gateway for stronger protection.

## Development

Run `python -m pip install pytest` and `python -m pytest -q` for the focused server tests. Three.js 0.170.0 is vendored in `static/vendor`; its MIT license is included. The loader imports are adjusted to resolve the local copy.
