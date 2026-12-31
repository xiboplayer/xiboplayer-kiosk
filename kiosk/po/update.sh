#!/bin/bash
# Bring the translations up to date with the texts in the code: run it after
# changing a text, and then translate what is new in ca.po and es.po. The
# tests fail while something is missing.
set -e
cd "$(dirname "$0")/.."
export LC_ALL=C.UTF-8 GIT_DIR=/nonexistent  # xgettext would ask git for the date
template=po/xiboplayer-kiosk.pot
find xiboplayer_kiosk -name '*.py' -not -path '*/tests/*' -not -name i18n.py | sort \
    | xgettext --files-from=- --from-code=UTF-8 --language=Python \
        --keyword=_ --keyword=N_ --keyword=ngettext:1,2 --add-comments=Translators \
        --add-location=file --no-wrap --package-name=xiboplayer-kiosk \
        --msgid-bugs-address=https://github.com/xiboplayer/xiboplayer-kiosk/issues \
        --output="$template"
# Only a date would change in it each time.
sed -i -e '/^"POT-Creation-Date:/d' -e 's/charset=CHARSET/charset=UTF-8/' "$template"
for file in po/*.po; do
    msgmerge --quiet --update --backup=none --no-fuzzy-matching --no-wrap --add-location=file "$file" "$template"
    msgattrib --no-obsolete --no-wrap --output-file="$file" "$file"
done
