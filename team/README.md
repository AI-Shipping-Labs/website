# Team

This directory drives the Team section of the About page (`/about#team`). Each person has one markdown file here. The file is not part of content sync: it lives in this repository and ships with the site.

## One file per person

Each file is named after the person, for example `vancesca-dinh.md`. It has YAML frontmatter followed by the bio. The bio is ordinary markdown, and each blank line starts a new paragraph.

```markdown
---
name: Vancesca Dinh
role: Teaching Assistant & Community Lead
section: team
order: 2
photo: team/vancesca-dinh.jpg
---

First bio paragraph.

Second bio paragraph.
```

| Field | Type | Required | Meaning |
|---|---|---|---|
| `name` | string | yes | Display name, rendered as the card heading |
| `role` | string | yes | Role line under the name |
| `section` | `team` or `cofounder` | yes | `team` is an active team card; `cofounder` is a compact co-founder credit |
| `order` | integer | yes | Sort key within its section, ascending; must be unique within the section |
| `photo` | string | no | Path relative to `static/`, for example `team/vancesca-dinh.jpg` or `alexey.png` |
| `linkedin` | URL | no | Must start with `https://`; shows a LinkedIn link |
| `credit` | string | no | One short line, used only by `cofounder` entries |

This `README.md` is documentation and is never shown as a team member.

## Edit your bio on GitHub

1. Open your file in `team/` on GitHub, for example `team/vancesca-dinh.md`.
2. Click the pencil icon (Edit this file).
3. Change the text below the second `---` line. Leave the frontmatter as it is unless your role changes.
4. Click Commit changes and commit directly to `main`.

Changes appear on the site after the next deploy. A push to `main` triggers the Deploy Dev workflow, which deploys both runtimes.

The test `content.tests.test_team` runs in CI and checks every file here. It flags a file that cannot be parsed, is missing a required field, has an invalid `section`, a non-integer or duplicate `order`, a `linkedin` that does not start with `https://`, or a `photo` path that is absolute or contains `..`. If a malformed file reaches the site anyway, the About page skips it and still loads.

## Add a photo

1. Upload a square JPEG to `static/team/<slug>.jpg`, for example `static/team/vancesca-dinh.jpg`.
2. Set `photo: team/<slug>.jpg` in your file.

Vancesca's file already points at `team/vancesca-dinh.jpg`, so uploading `static/team/vancesca-dinh.jpg` is all that is needed for her photo to appear. Until a photo file exists, the card shows the person's initials instead.

Alexey's photo stays at `static/alexey.png` because event hosts and call hosts use the same file. Do not move or rename it.

## Add a new person

1. Create `team/<first-name>-<last-name>.md` with the frontmatter above.
2. Use `section: team` and the next free `order` number in that section.
3. Optionally add a photo as described above.

## Co-founder credits

`section: cofounder` is for co-founders who are no longer on the active team. They appear below the team cards as one compact line with their name, `role`, the `credit` line, and an optional LinkedIn link. They have no photo or bio, so the body of a `cofounder` file is not shown.
