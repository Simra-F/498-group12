Add the following to testing parameters:

- **Full restart:** when a relevant change arrives mid-task, throw away the work and restart the chain from the planner with a fresh snapshot.
- **Fixed interval sync:** deliver V's updates every k agents, whether or not anything relevant changed.
- **Commit-triggered sync:** whenever any repository event happens, deliver every change, with no relevance filtering.
- **Change notices only:** tell agents only that a file or symbol changed, without the new content, so they must look it up themselves.
- **File refresh:** when a focus file changes, replace its outdated contents in the prompt with the current version (no issues, PRs or rules).
- **Final action check only:** no updates during the run; only the lead's output is checked against V and re-run if it diverges.
