# Step 4 — Generate a Garmin Authentication Token :key:

This is part of the [Getting Started](README.md#getting-started-dart) guide. You'll generate a token that proves to
Garmin you are logged in. The workflow will reuse it automatically on every run without ever prompting for credentials
again.

## Prerequisites :hammer_and_wrench:

* [`uv`](https://docs.astral.sh/uv/getting-started/installation/) installed on your machine

## Generate the token :computer:

Open a terminal and run the following command:

```shell
uv run https://raw.githubusercontent.com/chloevoyer/garmin-to-notion/main/scripts/generate-garmin-token.py
```

You will be prompted for:

1. Your Garmin email
2. Your Garmin password (hidden while typing)
3. Your 2FA code, if applicable (from your authenticator app or SMS)

Once complete, the script will print your token between two lines of `=` signs.
**Copy the entire JSON block** — everything from the opening `{` to the closing `}`, inclusive.

> **Getting a 429 error?** Garmin blocks certain IP ranges (VPNs, corporate networks, some ISPs) on their login
> endpoint. If this happens, try
> * disabling your VPN.
> * running the command while connected to your phone's mobile hotspot.
>
> Once the token is generated, this no longer matters — the daily sync never re-authenticates from scratch.

## Add the token to GitHub :lock:

* Go to your fork of this repository on GitHub
* Click the **Settings** tab
* In the left sidebar, go to **Secrets and variables → Actions**
* Click **New repository secret**
  * **Name:** `GARMIN_AUTH_TOKEN`
  * **Value:** paste the token you copied above
* Click **Add secret**

Once done, continue to [Step 5 — Set Environment Secrets](README.md#5-set-environment-secrets).

## Let the workflow save the refreshed token :arrows_counterclockwise:

Garmin hands out a new refresh token every time the token is refreshed, and the old one stops working after a few
days. The workflow therefore writes the refreshed token back to the `GARMIN_AUTH_TOKEN` secret at the end of each run.
To be allowed to do that it needs a GitHub token:

* On GitHub, go to **Settings → Developer settings → Personal access tokens → Fine-grained tokens** and click
  **Generate new token**
  * **Repository access:** *Only select repositories* → your fork of this repository
  * **Permissions → Repository permissions → Secrets:** *Read and write*
* Copy the token, then in your fork go to **Settings → Secrets and variables → Actions** and add it as a new
  repository secret named `GH_SECRETS_TOKEN`

When this GitHub token expires, generate a new one and update the `GH_SECRETS_TOKEN` secret.

## Token expiry :hourglass:

With `GH_SECRETS_TOKEN` set, the Garmin token is kept fresh automatically on each run. You should only need to repeat
this process if you change your Garmin password or revoke access from your Garmin account settings.

If the workflow fails with a **401 error** ("Failed to retrieve social profile"), Garmin no longer accepts the saved
token. Repeat the steps above to generate a new token and update the `GARMIN_AUTH_TOKEN` secret.
