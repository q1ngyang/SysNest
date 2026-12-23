" SysNest · Vim 9.2，兼顾 Debian 和 Ubuntu 随附的 Vim
" 使用 Vim 内置文件类型规则。终端中保留原生鼠标选择和复制。
set encoding=utf-8
scriptencoding utf-8
if has('iconv')
  set fileencodings=ucs-bom,utf-8,gb18030,latin1
endif
set helplang=cn,en
set history=1000 autoread confirm
set number cursorline scrolloff=3
set showmatch matchtime=2 showcmd ruler wildmenu
set laststatus=2
set statusline=%<%f%m%r%h%w%=%{&fileencoding==''?&encoding:&fileencoding}\ [%{&fileformat}]\ %y\ %l:%v\ %p%%
set incsearch hlsearch ignorecase smartcase
set autoindent shiftwidth=4 softtabstop=-1 expandtab
set completeopt=menuone,noselect
if v:version >= 902
  set completeopt+=fuzzy
endif
if has('gui_running') && has('clipboard')
  set clipboard+=unnamedplus
elseif has('mouse')
  set mouse=
endif

" 先给出常用缩进宽度，再交由文件类型插件处理 Makefile、Python 等特例。
filetype plugin indent on
if has('syntax')
  syntax enable
endif
