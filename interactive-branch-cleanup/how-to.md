# Interactive Local Git Branch Cleanup

A lightweight Bash utility to interactively audit and delete local Git branches. Perfect for developers with huge branch collection who want to clean their local environment without accidentally losing work.


## Features
- **Interactive Decision Making:** Prompts for every branch—never delete by accident.
- **Auto-Protection:** Automatically detects and skips your currently checked-out branch.
- **Case-Insensitive:** Accepts `y`, `Y`, `yes`, or `Yes`.
- **Safe Defaults:** Any unrecognized input is treated as a "No" to prevent accidental data loss.
- **Fast Feedback:** Echoes the branch name and Git's confirmation message for every action.

## Quick Start

### Installation
Clone this repository or simply download the script into your project root:

- step-1:

```bash
git clone https://github.com/Shakhlyn/how-to-guide.git
```

- step-2: Make the script executable
```bash
chmod +x interactive-branch-cleanup/interactive-branch-cleanup.sh
```
- step-3:Copy the script in your required project and run

- step-4: Running the script
```bash
./interactive-branch-cleanup.sh
```

