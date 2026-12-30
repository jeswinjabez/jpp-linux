# The page for `apt install j++`: set it up once

After this, every new release comes to the page by itself, and people get new versions with their normal updates.

You make a signing key. Debian uses it to check that a package really comes from you. **Whoever has the secret part of this
key can sign packages in your name.** So only you and GitHub's secret store have it. Never put it in a file of this
repository, in an issue, in a chat or in a mail.

## 1. Make the key

On your own Debian computer or server, as a normal user:

```
gpg --batch --passphrase '' --quick-generate-key "j++ packages" ed25519 sign never
gpg --armor --export-secret-keys "j++ packages"
```

The second command shows the secret key on the screen. You need the whole text, from `-----BEGIN PGP PRIVATE KEY BLOCK-----`
to `-----END PGP PRIVATE KEY BLOCK-----`, with both of these lines.

The key also stays on that computer, in the folder `.gnupg` of your user. That is your backup. If it gets lost, you need a
new key, and everybody has to install the new one by hand.

## 2. Give it to GitHub

1. Open the repository on GitHub, then **Settings**, **Secrets and variables**, **Actions**.
2. Click **New repository secret**.
3. Name: `APT_SIGNING_KEY`. Secret: paste the whole text.
4. Click **Add secret**. Nobody can read it there any more, also you can't.

Then clear the screen with the secret key: `clear`, and close the window.

## 3. Turn on the page

**Settings**, **Pages**. Under **Build and deployment**, choose **GitHub Actions** as the source.

## 4. Start it the first time

**Actions**, **apt install page**, **Run workflow**, and the green button. It takes about a minute. A green tick means the
page is there: `https://jeswinjabez.github.io/jpp-linux/`

The page has every version that is attached to a published release as `jpp_..._all.deb`. When you attach a file later, click
**Run workflow** again.

## Try it on your own computer first

```
sh jpp/repo/make.sh FOLDER_WITH_DEB_FILES EMPTY_FOLDER http://localhost:8000
```
