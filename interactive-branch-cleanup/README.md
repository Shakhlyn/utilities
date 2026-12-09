# Interactive Local Git Branch Cleanup

A lightweight Bash utility to interactively audit and delete local Git branches. Perfect for developers with huge branch collection who want to clean their local environment without accidentally losing work.


## Features
- **Interactive Decision Making:** Prompts for every branch—never delete by accident.
- **Auto-Protection:** Automatically detects and skips your currently checked-out branch.
- **Case-Insensitive:** Accepts `y`, `Y`, `yes`, or `Yes`.
- **Safe Defaults:** Any unrecognized input is treated as a "No" to prevent accidental data loss.
- **Fast Feedback:** Echoes the branch name and Git's confirmation message for every action.

## Quick Start

The script stays in one place, and you run it from inside any Git project. It acts on the branches of the repository you're in, so you never need to copy it into your projects.

### Step 1: Get the script

```bash
git clone https://github.com/Shakhlyn/utilities.git
```

### Step 2: Make it executable

```bash
chmod +x utilities/interactive-branch-cleanup/interactive-branch-cleanup.sh
```

### Step 3: Make it callable from anywhere

Pick **one** of the two options below. They are independent: use either one on its own.

The examples assume you cloned the repo into your home folder, so the script is at `~/utilities/interactive-branch-cleanup/interactive-branch-cleanup.sh`. If you cloned it somewhere else, change that path.

> Run the commands below **once, in your terminal**. Do not paste them into `~/.zshrc` / `~/.bashrc`: a line that appends to your rc file would run, and append again, every time a new shell starts.

#### Option A: Git subcommand

Git treats any executable on your `PATH` named `git-<name>` as `git <name>`. A symlink keeps the script in this repo, so updates apply automatically.

```bash
mkdir -p ~/.local/bin
ln -s "$HOME/utilities/interactive-branch-cleanup/interactive-branch-cleanup.sh" ~/.local/bin/git-branch-cleanup
```

If `~/.local/bin` is not already on your `PATH`, add it (use `~/.bashrc` for Bash):

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc
source ~/.zshrc
```

Usage, from inside any Git project:

```bash
git branch-cleanup
```

#### Option B: Shell alias

No symlink and no `PATH` change: the alias points straight at the script.

```bash
echo "alias branch-cleanup='$HOME/utilities/interactive-branch-cleanup/interactive-branch-cleanup.sh'" >> ~/.zshrc
source ~/.zshrc
```

This adds a line like this to `~/.zshrc`:

```bash
alias branch-cleanup='/home/<your-user>/utilities/interactive-branch-cleanup/interactive-branch-cleanup.sh'
```

Use `~/.bashrc` instead of `~/.zshrc` for Bash.

Usage, from inside any Git project:

```bash
branch-cleanup
```

#### Which one?

| | Git subcommand | Shell alias |
|---|---|---|
| Command | `git branch-cleanup` | `branch-cleanup` |
| Works in | Any shell, scripts, IDE terminals | Only your interactive shell |
| Setup | Symlink + `PATH` entry | One line in your rc file |

### Uninstall

- Git subcommand: `rm ~/.local/bin/git-branch-cleanup`
- Shell alias: delete the `alias branch-cleanup=...` line from your rc file

