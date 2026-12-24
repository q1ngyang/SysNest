# SysNest · 共享程序按版本安装，缓存和历史记录留在各自的家目录。
export ZSH='@OMZ@'
ZSH_CACHE_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/oh-my-zsh"
ZSH_COMPDUMP="$ZSH_CACHE_DIR/.zcompdump-$HOST-$ZSH_VERSION"
zstyle ':omz:update' mode disabled
ZSH_THEME="candy"
plugins=(git)
if [[ -r "$ZSH/oh-my-zsh.sh" ]]; then
  source "$ZSH/oh-my-zsh.sh"
fi
