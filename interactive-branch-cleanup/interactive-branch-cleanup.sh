#!/bin/bash

// we need to format the branches; otherwise from the current branch, this script show unusual behaviour
for b in $(git branch --format="%(refname:short)" | cat); do

    if [[ "$b" == "$(git branch --show-current)" ]]; then
        continue
    fi
	  read -p "do you want to delete this branch: $b? (y/n): " choice

    case "$choice" in
        [yY] | [yY][eE][sS])
            echo "deleting $b..."
            git branch -D "$b"
            ;;
        [nN] | [nN][oO])
            echo "Skipping $b..."
            ;;
        *)
            echo "invalid input, skipping $b anyway."
            ;;
    esac
    echo "------------------------------"
done

echo "=====Done===="

