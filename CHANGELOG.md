# Changelog

**English** · [Deutsch](CHANGELOG.de.md)

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

First version for testing, planned as 0.1.0.

### Added

- Check of dashboards for errors and deprecated settings
- Conversion between native cards, Mushroom, and Bubble Card in every direction
- New dashboard with the suggestions, the original is only read
- As an alternative, YAML to copy into a dashboard of your own
- Decisions with the options A, B, and C as real cards, and a report with everything that is different
- Warnings of rooms, such as open windows and motion, on the cards of Mushroom and Bubble Card, as a summary, or in a view of their own
- All lost functions with the affected cards and an alternative, already before the new dashboard is created
- Buttons in the report to edit a finding in the original, to accept it, to postpone it for 30 days, and to check again
- Accepted findings stay accepted in later checks, with a note if you like
- Now and new side by side for each finding with a finished suggestion, in the report and in the assistant
- **View findings one by one:** the assistant shows the comparison for each finding and the YAML to replace the card, also without a new dashboard
- YAML to replace cards in the report, too, folded
- Translated words in filters: the finding says how many entities the card shows now and afterwards, and which ones are wrongly visible or hidden at the moment
- New names for deprecated keys are only suggested if the installed card already knows them. For example, the floor plan understands `data` instead of `service_data` as of ha-floorplan 1.1.6
- Changes of a future Home Assistant version only appear once it is installed. What Home Assistant converts itself is not reported
- Automatic new check as soon as the original is saved
- Pop-ups for rooms with Bubble Card, and subviews from pop-ups on the way back
- Rules for the cards in files of their own, with the versions they are made for, and a hint if an installed card is newer
- English and German

### Removed

- Compared to the previous test versions: the groups load and simplification with the measurement, the hint about views without sections, and applying suggestions directly to the original with the actions `apply_finding` and `undo`. These suggestions depended on the purpose of a card, which the check does not know.
