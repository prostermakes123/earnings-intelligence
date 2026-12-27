# Run the backend 24/7 on a free Oracle Cloud VM

The paper-trading agent runs inside the backend process. On a PC it stops whenever the PC sleeps or shuts down.
On this VM it runs all the time. API keys stay in `backend/.env` on the VM, never in Git.
The backend listens on 127.0.0.1 only, so it is not reachable from the internet; you view it through an SSH tunnel.

## 1. Create the VM (Oracle Cloud console)

1. Sign up at cloud.oracle.com (Always Free; a card is used only for identity checks).
2. Compute → Instances → Create instance.
   - Image: **Canonical Ubuntu 24.04**.
   - Shape: **Ampere VM.Standard.A1.Flex**, 1 OCPU, 6 GB memory (Always Free eligible).
     If it says "out of capacity", try another availability domain, or use **VM.Standard.E2.1.Micro**.
   - SSH keys: **Generate a key pair**, then **Save private key**. Save it as `C:\Users\<you>\.ssh\oracle.key`.
   - Leave networking at the defaults. Do **not** open any port other than 22.
3. When it shows Running, copy the **Public IP address**.

## 2. Windows CMD: make the key usable and connect

```
icacls "%USERPROFILE%\.ssh\oracle.key" /inheritance:r
icacls "%USERPROFILE%\.ssh\oracle.key" /grant:r "%USERNAME%":R
ssh -i "%USERPROFILE%\.ssh\oracle.key" ubuntu@PUBLIC_IP
```

## 3. On the VM: install

```
sudo apt update && sudo apt install -y python3-venv git
git clone https://github.com/prostermakes123/earnings-intelligence.git
cd earnings-intelligence/backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
mkdir -p ../data
exit
```

## 4. Windows CMD: copy your keys and your paper account to the VM

Close the local backend window first, so the database is not mid-write. Then, from the project folder:

```
cd /d %USERPROFILE%\Downloads\earnings-intelligence
scp -i "%USERPROFILE%\.ssh\oracle.key" backend\.env ubuntu@PUBLIC_IP:earnings-intelligence/backend/.env
scp -i "%USERPROFILE%\.ssh\oracle.key" data\earnings.db ubuntu@PUBLIC_IP:earnings-intelligence/data/earnings.db
```

Copying `earnings.db` keeps your existing $100,000 account, its history, settings and Running state.
From now on the VM's copy is the real one: **don't start the backend on your PC any more**, or you will have two copies drifting apart.

## 5. On the VM: start it as a service

```
ssh -i "%USERPROFILE%\.ssh\oracle.key" ubuntu@PUBLIC_IP
sudo cp ~/earnings-intelligence/deploy/oracle/finance-intel.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now finance-intel
systemctl status finance-intel --no-pager
exit
```

`active (running)` means it works. It now survives reboots and restarts itself after a crash.
Logs: `journalctl -u finance-intel -n 100 --no-pager`.

## 6. Use the app (Windows CMD, two windows)

Window 1 (tunnel; leave it open):

```
ssh -i "%USERPROFILE%\.ssh\oracle.key" -N -L 8000:127.0.0.1:8000 ubuntu@PUBLIC_IP
```

Window 2:

```
cd /d %USERPROFILE%\Downloads\earnings-intelligence\frontend
npm.cmd run dev
```

Open http://localhost:5173. The page talks to the VM through the tunnel.
Closing both windows or turning off your PC does **not** stop the agent.

## Updating after code changes

```
ssh -i "%USERPROFILE%\.ssh\oracle.key" ubuntu@PUBLIC_IP
cd ~/earnings-intelligence && git pull && backend/.venv/bin/pip install -r backend/requirements.txt
sudo systemctl restart finance-intel
```

## Note on idle reclaim

Oracle may reclaim Always Free VMs that stay almost idle for 7 days. Upgrading the account to Pay As You Go
removes that rule and is still free while you stay within Always Free limits.
