# Wayfinding operations

Use `gh` in this checkout. Confirm the target with `gh repo view --json nameWithOwner`.

- List labels with `gh label list --search wayfinder --limit 100`. Create any missing `wayfinder:map`, `wayfinder:research`, `wayfinder:prototype`, `wayfinder:grilling` and `wayfinder:task` labels with `gh label create` as needed.
- Create the map with `gh issue create --title "$map_title" --label wayfinder:map --body-file "$map_body"`.
- Create each child with `gh issue create --title "$ticket_title" --label "wayfinder:$type" --parent "$map" --body-file "$ticket_body"`. For an existing issue, use `gh issue edit "$map" --add-sub-issue "$ticket"`.
- After the children have numbers, use `gh issue edit "$ticket" --add-blocked-by "$blocker"` for each dependency.
- Read the native frontier with `gh api --paginate "repos/{owner}/{repo}/issues/$map/sub_issues" --jq '.[] | select(.state == "open" and (.assignees | length) == 0 and .issue_dependencies_summary.blocked_by == 0) | {number, title, html_url}'`.
- Claim with `gh issue edit "$ticket" --add-assignee @me`. Resolve with `gh issue comment "$ticket" --body-file "$answer"`, then `gh issue close "$ticket"`. Add the titled link and gist to the current map body with `gh issue edit "$map" --body-file "$map_body"`.
