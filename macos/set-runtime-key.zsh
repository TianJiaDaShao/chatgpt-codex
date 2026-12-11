#!/bin/zsh -f
set -eu
umask 077
read -rs 'runtime_key?专用隧道密钥（输入隐藏）: '
print
print -r -- "$runtime_key" | "${0:A:h}/keychain-key" set
unset runtime_key
print '密钥已保存到登录钥匙串。'
