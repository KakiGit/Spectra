# PhotoEditor Draft

## Guidelines

* Use expertise of a professional photographer.
* Use expertise of a professional photo editor.
* Use expertise of a professional software developer.

## General

* It should work with Darktable. So it should be a lua module that can be loaded into Darktable.

## Workflows

- [Creating Previews](#creating-previews)
- [Group Previews](#group-previews)
- [AI Finding Good Ones](#ai-finding-good-ones)
- [AI Culling Photo](#ai-culling-photo)
- [Apply The Darktable Scene-Referred Workflow](#apply-the-darktable-scene-referred-workflow)

### Create Previews

* Creating low resolution jpeg previews in a `~/Pictures/PhotoEditor/previews/$(ROLL.NAME)` folder.
* Previews should have the same file name as the original.

### Group Previews

* Use computer vision technique Embedding-Based Matching with python to group the previews
* Put the previews to different folders with distingish folder name based on the Embedding-based Matching. Because sometimes one scene would take several photos, it would be good to group them before culling. But please improve it with your expertise of a professional photo editor if you have a better idea.

### AI Finding Good Ones

* Use AI with OpenAI python SDK to pick a few best ones from each group.
* Process photos in batches, sending individual images with filenames to the AI.
* Put the file names in `okay.txt` with one file each line.
* The `okay.txt` should be stored in the group's folder.

### AI Culling Photo

* Culling images using AI with the OpenAI python SDK on the images based on all `okay.txt`. (rate in Darktable 0-5, with 0 meaning it shouldn't be used, with 5 being a masterpiece, each group pick a few)

### Apply The Darktable Scene-Referred Workflow

* Use the preview image to analyze with AI how to improve.
* Follow `https://avidandrew.com/darktable-scene-referred-workflow.html`
* Apply the photo's parameter based on the AI's improvement analysis
