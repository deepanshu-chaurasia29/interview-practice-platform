# Deploy Prepbit to your Azure student VM

This guide sets up a **password-protected demo** on a new Ubuntu 24.04 VM. Build on Windows to save memory on the 1 GiB VM. The Python studio serves the built frontend, API and worker. Caddy provides HTTPS. The VM starts with an empty database. No laptop history or resumes are uploaded.

## 1. Check Azure first

1. In the Azure portal, open **Virtual machines → prepbit-server → Overview**. Confirm **Running** and the size **Standard_B2ats_v2**. If you are still on Review + create, deployment has not finished. Confirm the cost terms before creating anything.
2. Open the public IP resource **prepbit-server-ip → Configuration**. Enter an available **DNS name label** and save. Copy the **full DNS name** Azure displays, including any generated suffix. Use that exact hostname throughout, without `https://`, a port or a trailing slash. [Azure DNS label guide](https://learn.microsoft.com/en-us/azure/virtual-machines/create-fqdn)
3. In **VM → Networking → Network settings**, check that a network security group applies to the NIC or subnet. Check effective inbound TCP rules. Allow **80 and 443** from the internet for the web app and certificates. For **22**, use **My IP address** or your current public IPv4 address with `/32` as the source. Leave source ports as `*`. Never open 8000 or 5173. If SSH stops working after your home IP changes, update that source. [Azure networking](https://learn.microsoft.com/en-us/azure/virtual-network/ip-services/public-ip-addresses/)
4. Locate the private key saved when creating this VM. Keep it on your own PC. If you have lost it, stop and use Azure's SSH public key reset option with a new key pair. Do not share the private key.

The [student subscription](https://azure.microsoft.com/en-us/pricing/offers/ms-azr-0170p/) has limited credit. [Public IPv4](https://azure.microsoft.com/en-us/pricing/details/ip-addresses/) can use credit even while the VM is stopped. Keep the spending limit enabled and check **Cost Management → Cost analysis**. Sarvam has its own billing. Do not open this demo to anonymous users.

## 2. Build and upload from Windows PowerShell

Use the same PowerShell window for this section. Adjust the key path if necessary.

```powershell
Set-Location 'C:\Programming\PROJECTS\interview-practice-platform'
$dns = Read-Host 'Full Azure DNS name'
$key = "$HOME\Downloads\prepbit-server_key.pem"
if (!(Test-Path -LiteralPath $key -PathType Leaf)) { throw 'Set $key to the downloaded private key path first.' }
$vm = "azureuser@$dns"
Resolve-DnsName $dns -Type A
```

Compare the returned IPv4 address with the VM overview. On the first connection verify the host fingerprint before accepting. You can obtain it in Azure under **Run command → RunShellScript** using `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` for an ED25519 host key. [Azure SSH instructions](https://learn.microsoft.com/en-us/azure/virtual-machines/linux-vm-connect)

```powershell
ssh.exe -i $key $vm "hostname"
if ($LASTEXITCODE -ne 0) { throw 'Fix SSH before continuing.' }
npm.cmd --prefix frontend run build
if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
$bundle = Join-Path $env:TEMP 'prepbit-release.tar.gz'
tar.exe -czf $bundle --exclude=__pycache__ --exclude=*.pyc backend/prepbit backend/requirements.txt backend/files/prompts backend/files/config/settings.example.toml frontend/dist
if ($LASTEXITCODE -ne 0) { throw 'Packaging failed.' }
scp.exe -i $key $bundle "${vm}:prepbit-release.tar.gz"
if ($LASTEXITCODE -ne 0) { throw 'Upload failed.' }
ssh.exe -i $key $vm
```

## 3. Install on Ubuntu

Run the remaining shell commands in the SSH session. Stop if any step reports an error. These commands assume a fresh VM with no existing website.

```bash
sudo apt-get update
sudo apt-get install -y python3-venv caddy curl
sudo useradd --system --home-dir /var/lib/prepbit --create-home --shell /usr/sbin/nologin prepbit
sudo install -d -m 755 /opt/prepbit
sudo install -d -o prepbit -g prepbit -m 700 /var/lib/prepbit
sudo tar -xzf "$HOME/prepbit-release.tar.gz" -C /opt/prepbit --no-same-owner
cd /opt/prepbit/backend
sudo python3 -m venv .venv
sudo .venv/bin/python -m pip install --no-cache-dir -r requirements.txt
sudo -u prepbit env PREPBIT_SETTINGS_FILE=/var/lib/prepbit/settings.toml .venv/bin/python -m prepbit init-settings
sudo -u prepbit nano /var/lib/prepbit/settings.toml
```

## 4. Configure live providers

On Windows, open the existing private file in your own editor. Use `%LOCALAPPDATA%\Prepbit\config\settings.toml`. In the VM editor copy over only the provider sections, including voice settings. Replace the corresponding sections so each heading occurs once. Keep the newly generated Linux storage paths and the default `http://127.0.0.1:8000` listen address. Keep worker concurrency at 1. Never paste keys in chat, frontend code, terminal commands or Git.

Save with **Ctrl+O**, **Enter**, **Ctrl+X**. Check the settings and database.

```bash
sudo chmod 600 /var/lib/prepbit/settings.toml
sudo -u prepbit env PREPBIT_SETTINGS_FILE=/var/lib/prepbit/settings.toml .venv/bin/python -m prepbit check
```

Expect **Private settings and storage ready.** This validates configuration and storage. Live provider verification comes in step 7.

## 5. Start Prepbit automatically

```bash
sudo tee /etc/systemd/system/prepbit.service >/dev/null <<'UNIT'
[Unit]
Description=Prepbit Studio
After=network-online.target
Wants=network-online.target

[Service]
User=prepbit
Group=prepbit
WorkingDirectory=/opt/prepbit/backend
Environment=PREPBIT_SETTINGS_FILE=/var/lib/prepbit/settings.toml
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=/opt/prepbit/backend/.venv/bin/python -m prepbit studio
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=/var/lib/prepbit

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable --now prepbit
curl --retry 10 --retry-delay 2 --retry-connrefused -fsS http://127.0.0.1:8000/api/v1/ready
```

Continue only once the response is `{"status":"ready"}`. If it fails, inspect `sudo journalctl -u prepbit -n 40 --no-pager`. Do not share raw logs containing private data.

## 6. Enable a password and HTTPS

Run `caddy version` and then `caddy hash-password`. Enter a strong unique demo password at the hidden prompt. Copy the resulting **hash**. Open `sudo nano /etc/caddy/Caddyfile` and replace the default welcome site on this fresh VM with the block below. Replace **both** occurrences of `YOUR_AZURE_DNS` with the same full DNS name and **HASH_HERE** with the hash. For Caddy versions before 2.8, use `basicauth` instead of `basic_auth`. [Caddy authentication](https://caddyserver.com/docs/caddyfile/directives/basic_auth)

```caddyfile
YOUR_AZURE_DNS {
    @badWrite {
        method POST PUT PATCH DELETE
        not header Origin https://YOUR_AZURE_DNS
    }
    route {
        respond @badWrite 403
        basic_auth {
            demo HASH_HERE
        }
        reverse_proxy 127.0.0.1:8000 {
            header_up -Authorization
            header_up Host 127.0.0.1:8000
            header_up Origin http://127.0.0.1:8000
            header_down Set-Cookie "$" "; Secure"
        }
    }
}
```

The public site name and write-origin check must match exactly. Prepbit currently accepts loopback addresses only. The proxy validates the public origin before translating the headers. Keep the backend private. [Proxy headers](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy) · [Automatic HTTPS](https://caddyserver.com/docs/automatic-https)

```bash
sudo caddy validate --config /etc/caddy/Caddyfile && sudo systemctl enable --now caddy && sudo systemctl reload caddy
```

If HTTPS fails, check the DNS record, ports 80 and 443 and `sudo journalctl -u caddy -n 40 --no-pager`. Do not bypass certificate warnings.

## 7. Verify before sharing

1. Open a private browser window at `https://YOUR_AZURE_DNS/api/v1/ready`. Expect a login prompt. Use **demo** and the password you created. Confirm the status is **ready**. If the endpoint opens anonymously in a clean browser, stop and fix access control.
2. Open `https://YOUR_AZURE_DNS/`. The microphone requires a [secure browser context](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia). Upload your own resume. Confirm **AI evidence scan**, then test a question, voice playback, recording, transcript and feedback. Live actions use provider allowances. Never add `--local` to get around a failed test.
3. If uploads return 403, verify the exact browser hostname and the two hostname entries in the Caddyfile. If the service returns 502, check the local readiness endpoint and service logs.
4. Once access works, restrict SSH to your IP or remove the port 22 rule between administration sessions. Keep the private key safe. Back up the private data directory securely before replacing or deleting the VM. Deleting the VM with the OS disk removes its local SQLite history.

This is a single-VM demonstration. Before permitting open registration, add per-user access controls, request limits, provider spending caps and a tested backup plan.
