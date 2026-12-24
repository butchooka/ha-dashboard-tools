# Dashboard Tools for Home Assistant

**English** · [Deutsch](README.de.md)

Dashboard Tools checks your dashboards for errors, load, and outdated settings, and converts them between the native cards, Mushroom, and Bubble Card. The original only changes if you explicitly apply a suggestion to it. The result is a new dashboard, in which you compare the options with your own entities before you decide.

![The same section with native cards, Mushroom, and Bubble Card](docs/images/cards.en.png)

## Features

- **Check:** finds filters without a match, missing entities, settings without effect, deprecated keys, expensive templates, unused resources, and much more. Every finding has its place, the reason, a suggestion, and what changes with it.
- **Convert:** between the native cards, Mushroom, and Bubble Card in every direction. Entities, names, controls, actions, visibility, and layout stay the same.
- **Decide with real cards:** if there is no exact counterpart, the options A, B, and C are next to each other, with your own entities. The new dashboard follows your choice immediately.
- **Pop-ups:** with Bubble Card, the view of a room can open as a pop-up.
- **Nothing disappears silently:** the report lists everything that is missing, different, or unknown. For each lost function, it names the affected cards and an alternative.
- **Warnings of rooms stay:** open windows and motion of an area card are also on the room cards of Mushroom and Bubble Card, or on request together at the top or in a view of their own.
- **Work on the findings:** buttons in the report edit, accept, or postpone each finding for 30 days. Many suggestions can be applied directly to the original, and taken back.
- **Solve one by one:** For each finding, the assistant shows the solution and the YAML to replace the card, or applies it directly after a confirmation. This needs no new dashboard.
- **Links** lead to the new dashboard instead of the old one.
- Only native cards for decisions and report, set up completely in the user interface. English and German.

![Selection, result, and details of a check](docs/images/check.en.png)

## Requirements

- Home Assistant 2026.12 or newer
- A new dashboard for the result, because an integration cannot create one
- For conversions: [Mushroom](https://github.com/piitaya/lovelace-mushroom) 5 or [Bubble Card](https://github.com/Clooos/Bubble-Card) 3.2 or newer. The assistant shows the link to the Marketplace if the cards are missing.

<!-- ha-marketplace:exclude-start -->
## Installation

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=butchooka&repository=ha-dashboard-tools&category=integration)

1. Select the button above. Or open **Marketplace** > **Add from link** and enter `https://github.com/butchooka/ha-dashboard-tools`.
2. Select **Install**.

**Manual installation:** copy the folder `custom_components/dashboard_tools` into the folder `custom_components` of your configuration, and restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

## Configuration

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=dashboard_tools)

1. Go to **Settings** > **Dashboards** > **Add dashboard**, and create a **New dashboard from scratch**. Do not add cards, the heading from Home Assistant does no harm.
2. Go to **Settings** > **Devices & services** > **Add integration**, and select **Dashboard Tools**. The first project starts right after that. For all others, open the integration and select **Check or convert a dashboard**.
3. Select the dashboard and the goal. A check also counts changes of states for 30 seconds, to measure the load.
4. Look at the result, and select **Create a new dashboard**. With **Accept findings**, a check also works without a new dashboard.
5. The new dashboard has two additional views at the end: **Decisions** and **Report**. Answer the questions, everything else in the dashboard changes immediately.
6. Select **Finish**. It removes both views and the project, and the new dashboard stays.

![Decisions with real cards](docs/images/decisions.en.png)

The cards in **Decisions** are real, so using them controls your devices.

If you change the new dashboard by hand before you finish, it is not overwritten any more. To start again with the current state of the original, select the gear icon of the project and **Calculate again**.

### Work on the findings

- **Edit** opens the view of the original, ready to be changed. The report names the section and the card, headings count, too. A few seconds after you save, the report checks itself again, and corrected findings disappear.
- **Apply to original** makes the suggested change in the original immediately, after a confirmation. The button is only there if the integration can make the change on its own. **Take back the last change** restores the previous state, as long as the same view was not changed afterwards.
- **Accept** leaves everything as it is, also in the new dashboard. **Show again** takes that back. If another card has the same problem, the finding appears again.
- **Postpone 30 days** hides the finding, and it returns on its own afterwards.
- **Note** leads to the integration. Select the gear icon of the project and **Findings and notes** there. You can also enter other periods.
- **Check again** reads the original immediately, for example after changes of entities. The load is not measured again, **Calculate again** of the project does that.

These buttons only work for administrators. Accepted and postponed findings belong to their dashboard, and stay after **Finish**, until the integration is removed. Dashboards from YAML files can only be changed by hand.

### Solve findings one by one

At the result of a check, select **Solve findings one by one** and then a finding. You see the solution, the place, and the YAML of the finished card:

- **By hand:** copy the YAML, edit the card, select **Show code editor**, and replace everything. **Show the next step** continues if there are several cards.
- **Apply to the original now** changes the dashboard immediately. Afterwards, the result offers **Take back the last change**.
- **Leave it and accept** hides the finding from now on.

With many filter cards, you see for each one if it can be replaced, and why others should stay. For expensive templates, there is a prepared template sensor for `configuration.yaml` and the matching card. These two steps only work by hand.

Short YAML is also in the report, folded.

### YAML to copy

Instead of **Create a new dashboard**, you can also select **Show YAML to copy** at the result:

1. Enter the address of the new dashboard, for example `my-dashboard`. Links between the views contain it.
2. Copy the text, and paste it into the new dashboard in **Edit** > **Raw configuration editor**.

The YAML contains all recommendations, but neither decisions nor the report. The integration writes nothing and creates no project.

### What is checked

| Group | Examples |
| --- | --- |
| Errors | Filters without a match, translated words instead of states, missing entities, unknown keys, two similar cards visible at once, "unavailable" that looks like another state |
| Future | Deprecated keys with their source, projects with a successor or without updates, views without sections |
| Load | Templates which watch many entities, long history charts, many filter cards, duplicate, unused, and large resources |
| Simplification | Filters for short lists, several filters for the same entities, additional cards with a single use, fixed colors, default values, duplicate cards |

Small corrections are one question together. All others can be decided one by one.

For filters:

- Short lists become cards with fixed entities. Filters by area, floor, label, or group stay, because they find new devices on their own.
- Rules which match nothing at the moment are only listed in the report. They may be meant for later.

### How cards are converted

| Native | Mushroom | Bubble Card |
| --- | --- | --- |
| Tile, button, and similar cards | The card for the domain, for example Light or Cover | Button, slider, cover, climate, media player, or select |
| Heading | Title | Separator |
| Badges | Template badge or chips | Bar with small buttons, they stay in views without sections |
| Area | Template card | Button, with a pop-up |
| Entities, glance | Stays, or becomes single cards | Stays, or becomes single cards |
| Charts, weather, map, special cards | Stay as they are | Stay as they are |

Cards inside of stacks, conditional cards, and filter cards are converted, too.

### Decisions

| Case | Options |
| --- | --- |
| A control or an action has no counterpart | Without it, with an additional card, or the original card |
| The content is calculated by a template | The original card, the most similar card, or leave it out |
| Area card | One card, a pop-up or the original card, a subview |
| Warnings of an area card, for example open windows | On the room card, as a summary above the rooms, or in a view of their own |

Equal cases are decided together, for example for all rooms.

## Known limitations

- Dashboards which Home Assistant generates cannot be checked or converted. Dashboards from YAML files can only be the original.
- With Mushroom, the room card only shows the first warning, like the compact area card. Bubble Card shows all of them.
- New sensors of a room appear after **Check again**, the area card finds them on its own.
- Cards from other projects stay as they are. From [button-card](https://github.com/custom-cards/button-card), only simple cards without templates are converted.
- Own styles, for example with `card_mod`, are not taken over. The report lists them.
- The load is a sample of 30 seconds, and different at other times of the day.
- The rules are made for certain versions of the cards. If you have installed a newer one, there is a hint in **Settings** > **System** > **Repairs**.

## License

[MIT](LICENSE)
