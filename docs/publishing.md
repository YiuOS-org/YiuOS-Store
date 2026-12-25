# Publishing an app

You need a PC with Linux, or Windows 11 with Ubuntu inside it (WSL).

## Set up once

1. **Windows only:** open PowerShell, run `wsl --install -d Ubuntu-24.04`, restart, and
   open **Ubuntu** from the Start menu.
2. Install the tools and this project:

   ```bash
   sudo apt update
   sudo apt install -y git python3-venv openjdk-21-jre-headless apksigner
   git clone https://github.com/YiuOS-org/YiuOS-Store.git
   cd YiuOS-Store
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   ```

3. Make the key that signs the list:

   ```bash
   .venv/bin/python -m yiustore setup
   ```

4. **Copy the whole `.yiuos-store` folder from your home folder to a second safe place**,
   such as a USB stick. Never share it or put it on GitHub. If you lose it, every phone
   needs a new YiuOS version before it can get updates again.
5. Sign in to GitHub on the PC. The easiest way is `sudo apt install gh`, then
   `gh auth login` and `gh auth setup-git`.

From now on, start each time by opening Ubuntu and running `cd YiuOS-Store`.

## Prepare the app file

Make a **release** build, signed with **your own** key. Always use the same key: phones
refuse an update signed with a different one. For Yoinker and What-A-Browser, use the file
with `arm64-v8a` in its name.

In Windows, your Downloads folder is `/mnt/c/Users/YOUR-NAME/Downloads` inside Ubuntu.

## Check it

```bash
.venv/bin/python -m yiustore check path/to/app.apk
```

It says `ready`, or lists what is wrong. The first time, an app may have **no confirmed
key yet**. If the file is your real release, copy the key it shows into that app's
`signer` in `catalog.json`. Then save the change to GitHub:

```bash
git commit -am "Confirm an app key" && git push
```

Add `--projects FOLDER`, with the folder that holds your apps' source projects, to also
check that no key file is in them.

## Publish it

```bash
.venv/bin/python -m yiustore publish path/to/app.apk
```

It shows what will change and asks before uploading. Several files can go in one command.
Without any file, it publishes new texts and Recommended apps.

If it stops, it says why and whether anything was published. The key folder also remembers
when you last published, so the command notices if someone puts an old list back.

**The first time only:** on GitHub, open YiuOS-Store, **Settings → Pages**, choose
**Deploy from a branch**, then `gh-pages` and `/ (root)`, and press **Save**.

## Try it on any Android phone

1. Install [F-Droid](https://f-droid.org).
2. Open its settings, then the repositories, and add the address that `publish` showed.
3. Check that the fingerprint is the same as the one `publish` showed.
4. Install an app from the list. After you publish a newer version, update it.
