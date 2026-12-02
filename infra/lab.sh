#!/bin/sh
# The lab worker: keeps a clone of the repository in /lab/repo (main checked out) that the coder branches from and
# lands on, then runs `gpai lab`. Pushing uses the token in /run/secrets/gp/github_token.
set -eu
token_file=/run/secrets/gp/github_token
git config --global credential.helper "!f() { echo username=x-access-token; echo password=\$(cat $token_file); }; f"
git config --global user.name "gpai coder"
git config --global user.email "coder@gpai.local"
if [ ! -d /lab/repo/.git ]; then
  git clone https://github.com/AyAggarwal/gp.git /lab/repo
fi
git -C /lab/repo checkout -q main
git -C /lab/repo pull -q --ff-only origin main
exec gpai --config /srv/gp/gpai.toml lab
