#!/usr/bin/env bash
# Create the GitHub sandbox repositories for all four Taskboxes (JavaScript, Python, Java, C++) and push each seed
# from repos/<language>. Repository names come from `repo:` in tasks/<language>.yaml; they are created under your
# account. Run once, from the project root:
#   bash scripts/create_sandboxes.sh            # public repos under your account (needs `gh auth login`)
#   VISIBILITY=private bash scripts/create_sandboxes.sh
# Experiments reset `main` to the seed before every run, so use these repositories only as sandboxes.
set -euo pipefail
OWNER="${OWNER:-$(gh api user -q .login)}"
VISIBILITY="${VISIBILITY:-public}"
for LANG in javascript python java cpp; do
  TASK_REPO="$(sed -n 's/^repo:[[:space:]]*\([^[:space:]#]*\).*/\1/p' "tasks/$LANG.yaml")"
  NAME="${TASK_REPO#*/}"
  if [ "${TASK_REPO%%/*}" != "$OWNER" ]; then
    echo "note: tasks/$LANG.yaml has repo: $TASK_REPO; change it to $OWNER/$NAME"
  fi
  if gh repo view "$OWNER/$NAME" >/dev/null 2>&1; then
    echo "$OWNER/$NAME exists, skipping"; continue
  fi
  gh repo create "$OWNER/$NAME" "--$VISIBILITY" --description "Taskbox ($LANG): sandbox for context-drift experiments"
  TMP="$(mktemp -d)"
  cp -R "repos/$LANG/." "$TMP/"
  (cd "$TMP" && git init -q -b main && git add -A && git commit -q -m "Taskbox seed" \
     && git remote add origin "https://github.com/$OWNER/$NAME.git" && git push -q -u origin main)
  rm -rf "$TMP"
  if [ "$LANG" = javascript ]; then   # the JavaScript Taskbox is a web page: GitHub Pages shows every change live
    gh api -X POST "repos/$OWNER/$NAME/pages" -f "source[branch]=main" -f "source[path]=/" >/dev/null 2>&1 \
      && echo "GitHub Pages: https://$OWNER.github.io/$NAME/" \
      || echo "GitHub Pages not enabled (enable it in the repo's Settings > Pages if you want the live site)"
  fi
  echo "created https://github.com/$OWNER/$NAME"
done
