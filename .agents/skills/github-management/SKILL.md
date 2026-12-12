---
name: github-management
description: Review toolkit Git changes and prepare publication.
---

# GitHub management

1. Verify git rev-parse --show-toplevel and git status -sb. Check branch tracking and the intended destination without displaying credentials.
2. Review git diff and git diff --cached. Check .gitmodules and git ls-files -s for submodules and machine-specific links. Exclude private data, environment files and unrelated edits.
3. Stage explicit paths for requested commits. Check git diff --cached --check and review the staged file list. Push only when requested, verify the remote branch, and report any divergence without force pushing.
