# Shared demo script; record it through pyarch-demo-light.tape and
# pyarch-demo-dark.tape, which set the output file and the margin colour.

Set Shell "bash"
Set Width 1640
Set Height 760
Set FontFamily "JetBrains Mono"
Set FontSize 19
Set LineHeight 1.25
Set TypingSpeed 44ms
Set CursorBlink false
Set Theme "OneDark"
Set Padding 28
Set Margin 40
Set WindowBar Colorful
Set WindowBarSize 40
Set BorderRadius 12

Hide
Type "export LANG=C.UTF-8 LC_ALL=C.UTF-8"
Enter
Type `export PS1=$'\[\e[2m\]\W\[\e[0m\] \[\e[35m\e[1m\]\u276f\[\e[0m\] '`
Enter
Type "mkdir -p /tmp/demo && cd /tmp/demo && rm -rf myapp && clear"
Enter
Show

Type "# 1. Create a project. pyarch asks only what flags did not set"
Enter
Sleep 1.2s
Type "pyarch init"
Sleep 400ms
Enter
Wait+Screen@30s /Project name/
Sleep 1.2s
Type "myapp"
Sleep 800ms
Enter
Wait+Screen@10s /Architecture/
Sleep 1.6s
Down
Sleep 1.2s
Enter
Wait+Screen@10s /Database/
Sleep 2s
Down
Sleep 2s
Enter
Wait+Screen@10s /Database access/
Sleep 2.4s
Enter
Wait+Screen@10s /Add auth/
Sleep 2s
Type "y"
Wait+Screen@10s /Add redis/
Sleep 2s
Type "n"
Wait+Screen@10s /Rename default folders/
Sleep 2s
Type "n"
Wait+Screen@10s /Creating myapp/
Sleep 2s
Hide
Wait+Screen@5m /Next steps/
Show
Sleep 4.8s

Hide
Type "clear"
Enter
Show
Type "# 2. Add a CRUD module and protect its routes with auth"
Enter
Sleep 1.2s
Type "cd myapp"
Enter
Sleep 640ms
Type "pyarch generate module book"
Sleep 400ms
Enter
Wait+Screen@1m /Protect routes/
Sleep 2s
Type "y"
Wait+Screen@2m /Created module/
Sleep 4.8s

Hide
Type "clear"
Enter
Show
Type "# 3. See what the project contains"
Enter
Sleep 1.2s
Type "pyarch info"
Sleep 400ms
Enter
Wait+Screen@1m /Integrations/
Sleep 4.8s
