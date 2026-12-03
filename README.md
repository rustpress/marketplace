# RustPress Marketplace

The catalog of plugins and themes shown under **Admin > Marketplace** in [RustPress](https://github.com/goagain/rustpress).

This repository only lists packages. The packages themselves are files in GitHub releases of their authors' repositories.

## Publish a package

1. Build it with `cargo rustpress plugin pack --release` or `cargo rustpress theme pack <directory>`.
2. Attach the file to a GitHub release in your repository.
3. Add `packages/plugins/<id>.toml` or `packages/themes/<id>.toml` here in a pull request:

   ```toml
   repository = "you/your-plugin"

   [[versions]]
   version = "1.0.0"
   url = "https://github.com/you/your-plugin/releases/download/v1.0.0/your-plugin.rpk"
   sha256 = "..."    # sha256sum your-plugin.rpk
   ```

The name, description, author and permissions are read from the package. Plugin IDs look like `yourname.plugin`. To link to something other than the repository, add `homepage = "https://..."`.

To publish an update, add another `[[versions]]` block.

## Rules

- **Published versions are final.** A fix is a new version. Keep old release files, since the index is rebuilt from them.
- **A package stays with its repository,** so nobody else can publish an update for it.
- **Withdraw a version** that must not be used by adding `withdrawn = "reason"` to it. It can no longer be installed, and administrators who have it see the reason.

Every pull request is checked automatically and then reviewed. Reviewers look at the source code, and at whether the plugin needs the permissions it asks for.

## How it works

After a change on `main`, a workflow downloads every package, compares it with its SHA-256 and writes [`v1/index.json`](https://raw.githubusercontent.com/rustpress/marketplace/index/v1/index.json) to the `index` branch. Servers download packages directly from the release, and refuse a file with another SHA-256 or with other permissions than the index shows.

A review does not guarantee that a package is harmless. Plugins run in a sandbox with only the permissions you grant, and themes cannot run code.

To run the checks yourself, use `python tools/build_index.py`.
