# Changelog

**English** · [Deutsch](CHANGELOG.de.md)

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

First version for testing, planned as 0.1.0.

### Added

- Check of dashboards for errors, future changes, load, and simplifications, with a measurement of the load
- Conversion between native cards, Mushroom, and Bubble Card in every direction
- New dashboard with the suggestions, the original stays unchanged
- As an alternative, YAML to copy into a dashboard of your own
- Decisions with the options A, B, and C as real cards, and a report with everything that is different
- Warnings of rooms, such as open windows and motion, on the cards of Mushroom and Bubble Card, as a summary, or in a view of their own
- All lost functions with the affected cards and an alternative, already before the new dashboard is created
- Buttons in the report to edit a finding in the original, to accept it, to postpone it for 30 days, and to check again
- Accepted findings stay accepted in later checks, with a note if you like
- Apply single suggestions directly to the original, and take them back
- **Solve findings one by one:** the assistant shows the solution for each finding, the YAML to replace the card, and changes the original directly if you like, also without a new dashboard
- YAML to replace cards in the report, too, folded
- Specific solutions for a high load: advice for each filter card, a prepared sensor for expensive templates, shorter history charts, and the cards which use a large resource
- Translated words in filters: the finding names the entities which are wrongly visible or hidden at the moment
- Automatic new check as soon as the original is saved
- Pop-ups for rooms with Bubble Card, and subviews from pop-ups on the way back
- Rules for the cards in files of their own, with the versions they are made for, and a hint if an installed card is newer
- English and German
