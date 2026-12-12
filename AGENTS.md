# Agent instructions

AC Optimiser is a Home Assistant custom integration, installed through the HA Marketplace (formerly HACS). See README.md for what it does.

## Checks

```bash
.venv/bin/python -m pytest tests -q
.venv/bin/ruff check .
```

Once per clone, install the hook: `.venv/bin/pip install pre-commit`, then `.venv/bin/pre-commit install`. The hook runs ruff on the staged Python files and a syntax check on the staged card JS. Fix what it finds in the same commit. After upgrading ruff, run `.venv/bin/pre-commit run --all-files`.

## Writing

This applies to commit messages, release notes, README text and comments.

- Say what changed and what the user will notice or has to do. Leave out how hard it was, how good it is, and how it was built, unless the reader needs that to act.
- Use plain words. Don't write "seamless", "robust", "powerful", "enhanced", "streamlined", "leverage", "comprehensive", "effortless", or "introducing". Don't use emoji.
- No em dashes. Use a comma, colon, brackets or a new sentence.
- Use the README's spelling (Australian English: behaviour, colour).
- One fact per sentence. Don't pad lists to three items, and don't end a section with a summary of itself.
- Keep a neutral, precise register. Name the subject, because "it" must not be ambiguous. Prefer exact terms ("immediately", "on Save", "every 5 minutes") to conversational ones ("straight away", "kicks in", "under the hood").
- Be specific: name the entity, option, action or card key, and give the old and new value.
- If unsure whether something changed for users, check the diff. Don't guess.

## Commits

- Subject: what changed, from the user's side, in the imperative. Add the version in brackets when the commit sets one: `Decide immediately when presence changes (0.3.1)`.
- Body: why, then what. Keep it short. Mention anything that changes what is sent to the AC.
- Don't commit personal data: real entity ids, schedules, wake times, addresses, tokens. Tests and docs use made-up names.

## Versions

- The version lives in `custom_components/ac_optimiser/manifest.json` and `VERSION` in `const.py`. Keep them equal.
- `0.x.y`:
  - Bump `y` for fixes.
  - Bump `x` for new features and for anything the user has to act on.
- The release tag is the version exactly, with no `v` (for example `0.4.0`). The Marketplace shows the tag as the installed version, so it must match the manifest.
- A pre-release is the version it leads to plus `bN`, counting from 1 (for example `0.4.1b1`). See Pre-releases.

## Release notes

GitHub Releases are the changelog. The Marketplace shows them in the update dialog, so write them for someone deciding whether to update. There is no CHANGELOG file.

Write them from `git log <previous tag>..HEAD` and the diff, not from memory. Leave out internal changes such as refactors, tests and tooling, unless they change behaviour.

Only describe the integration. Don't add lines about installing, updating or the Marketplace unless this release changes them. Don't add reassurance or framing ("first release", "as always", "under the hood"). Every sentence must say what changed for the user.

Name the features and what they do; the README has the detail. Leave out:
- how it works ("the integration loads the card", "re-reads the schedule");
- what a user would assume anyway ("other data is kept", "changes are saved on Save", "times are in the server's time zone");
- consequences that follow from the feature ("this can change what is sent to the AC");
- edge cases and small UI behaviour;
- advice to check settings or data ("check that each schedule's `min` and `max` are the band you want").

Sections, in this order. Leave out any that are empty.

1. **Breaking changes.** Anything that needs the user to act, stops something working, or changes what something means. Examples:
   - renamed or removed entities, options, actions or card keys;
   - a config entry migration;
   - a different default that changes what the integration does (a card default that only changes how something looks is an other change);
   - Active control no longer doing something it did, or a setting or state now meaning something else.

   Start each item with the change in bold. Then say what happens on upgrade (migrated automatically, or what to edit by hand).
2. **Behaviour changes.** Significant changes to what Active control sends to the AC, or when, that need no action and keep the meaning of everything. For example, a shorter delay or a different threshold. One line each, with the old and new value.
3. **New.** One short paragraph per feature, saying what it does for the user, with a link to its README section. Bullets for details only if there are several.
4. **Fixes.** One line each: the symptom the user saw, then what happens now. A fix that makes the integration do what the README says belongs here, even when it changes what is sent to the AC. Say so in the item.
5. **Other changes.** Smaller behaviour or wording changes users might notice.

End with `**Full changelog**: https://github.com/othrayte/ha-ac-optimiser/compare/<previous>...<new>`. With no previous tag, link `https://github.com/othrayte/ha-ac-optimiser/commits/<new>` instead.

The first published release also has a last section, **Added before <version>**, placed before the full changelog link. It has one line per earlier version, saying what that version added, with no introduction.

**Screenshots.** Add a screenshot for each major new feature, such as a new card, dialog or page, in the release notes and in its README section.
- Use the light theme.
- Capture from a test HA with made-up names and data. Never use the user's own HA, names, schedules or entity ids.
- Crop to the feature. Nothing of the page behind may show: no sidebar, user name, URL or other cards.
- Store the images in `docs/images/`. Link them from the release notes by the tag: `https://raw.githubusercontent.com/othrayte/ha-ac-optimiser/<version>/docs/images/<file>`.
- Take them at 2x pixel density, and embed them with `<img src="..." alt="..." width="...">` at half the image's pixel width, in the README and the release notes. A plain `![]()` shows them at twice their size on GitHub.

For a fixes-only release, start with one sentence: "Fixes for 0.4." Then use the sections as above.

Example item:

```markdown
## Breaking changes

- **The card's `graph: none` is now `show_graph: false`.** Edit the card to switch the graph off again.
```

## Review before posting

Anything posted publicly (release notes, pull request descriptions, issue or PR comments) must be reviewed by a separate agent before it is shown to the user for approval.

- Start a fresh agent that has not seen the drafting. Give it the draft, this file, and the commit range or diff it describes. Don't give it your reasoning or say what you think is right.
- Ask it to report findings, not to rewrite. It checks that:
  - every claim is true against the code and diff;
  - no user-visible change is missing, and nothing internal is included;
  - the text follows the Writing and Release notes rules above;
  - screenshots show no personal data and nothing outside the feature.
- Fix what it finds. If the changes are substantial, review again with a new agent.
- When showing the draft to the user, list the findings and what was changed for each.

## Doing a release

Only when asked. Tags and releases are public and are offered to every install.

1. Pick the version (see Versions) and update the manifest and `const.py`.
2. Run the checks. Stop if anything fails.
3. Draft the notes, get them reviewed (see Review before posting), then show them to the user. Change them until they approve. Review again if the changes are substantial.
4. Commit, then `git tag <version>` and `git push origin main <version>`. If the tag was already pushed but no release was published, and the release must include later commits, ask the user before moving it (`git tag -f <version>`, then `git push -f origin <version>`). Never move the tag of a published release.
5. Publish: `gh release create <version> --title <version> --notes-file <file>`.
6. Check it: `gh release view <version>`. The Marketplace picks it up on its next refresh.

## Pre-releases

The Marketplace only installs published releases, not the default branch. To test changes on main on a real HA before a release, publish a pre-release. The Marketplace offers it only to installs that have the repository's **Pre-release** switch on, and only while it is newer than the latest stable release.

Only when asked. Follow Doing a release, with these differences:

1. The version is `x.y.zbN` (see Versions).
2. The notes start with one sentence: "Pre-release of <x.y.z>, for testing." Then use the usual sections for the changes since the last stable release. Compare the full changelog link against the last stable tag.
3. Publish with `gh release create <version> --title <version> --prerelease --notes-file <file>`.

For the stable release that follows, set the version to `x.y.z`. Write its notes for everything since the last stable release, not since the pre-release.
