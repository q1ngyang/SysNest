" SysNest · Vim 9.2 / Vim 8.2+
" 保留原配置的编辑习惯。使用传统 Vim 脚本，同一份文件可用于旧版服务器。

" ==================== 个人选项 ====================
" 新建 .sh 文件时自动插入脚本头。0 关闭，1 开启。已有文件不受影响。
" 作者留空时使用当前登录名，博客留空时省略这一行。
let g:sysnest_shell_header = 0
let g:sysnest_header_author = ''
let g:sysnest_header_blog = ''

" ==================== 全局配置 ====================
" 关闭 vi 兼容模式，设置历史记录步数。重新载入配置时保留其他选项。
if &compatible
  set nocompatible
endif
set history=1000
" 文件在外部修改后自动重读。处理未保存或只读文件时弹出确认。
set autoread confirm
" 报告命令改变的行数。执行宏命令时推迟重绘。
set report=0 lazyredraw
" 原配置可将全大写的全局变量保存到 viminfo。共享机器上默认不保存。
" set viminfo+=!

" ==================== 编码和中文帮助 ====================
set encoding=utf-8
scriptencoding utf-8
if has('iconv')
  " 优先识别字节顺序标记和 UTF-8。GB18030 兼容 GBK、GB2312 和 CP936。
  " 日文编码有歧义时，可手动使用 :e ++enc=shift-jis 重新打开。
  set fileencodings=ucs-bom,utf-8,gb18030,shift-jis,latin1
endif
" 终端编码跟随终端环境，帮助优先中文，缺少中文帮助时回退英文。
set helplang=cn,en
if exists('+langmenu')
  set langmenu=zh_CN.UTF-8
endif

" ==================== Vim 界面和高亮 ====================
" 显示行数、标尺、输入的命令。光标与窗口上下边缘保持三行距离。
set number ruler showcmd scrolloff=3
" 被分割的窗口间显示空白，便于阅读。
let &fillchars = 'vert: ,stl: ,stlnc: '
" 匹配括号高亮时间为两个十分之一秒。
set showmatch matchtime=2
" 进入插入模式时高亮当前行，退出插入模式时取消。
set cursorline
augroup SysNestCursor
  autocmd!
  autocmd InsertEnter * setlocal cursorline
  autocmd InsertLeave * setlocal nocursorline
augroup END

" 状态栏显示完整文件名、修改标记、编码、格式、类型、行列、进度及时间。
" %F 完整路径，%m 已修改，%r 只读，%Y 文件类型，%l 行号，%v 屏幕列号。
" %= 右边的内容靠右对齐，%< 标出窗口太窄时优先截断的位置。
set laststatus=2
let &statusline = '%<%F%m%r%h%w%=%{empty(&fileencoding)?&encoding:&fileencoding}'
      \ . ' [FORMAT=%{&fileformat}] [TYPE=%Y] [POS=%l,%v][%p%%] %{strftime("%d/%m/%y - %H:%M")}'

" ==================== 文字处理 ====================
" 自动缩进继承上一行，缩进宽度为 4。具体语言交给 Vim 自带的缩进脚本。
" 临时开关自动缩进可用 :set ai 和 :set noai。:set list 可以看清 Tab。
set autoindent smartindent shiftwidth=4
set wrap
" 允许方向键、h、l 跨越行边界，保留空格键和退格键原来的行为。
set whichwrap+=<,>,h,l
" 下划线已在默认列表中。按单词移动和搜索时也识别这些常用符号。
set iskeyword+=$,%,#,-
" 搜索时不区分大小写，逐字符搜索并高亮所有匹配。
" :set noic 临时区分大小写，:set ic 恢复。:nohlsearch 清除本次高亮。
set magic ignorecase nosmartcase incsearch hlsearch
" 保留原版替换习惯。:s/a/b/ 替换本行所有 a，:s/a/b/g 只替换第一个。
set gdefault

" ==================== 代码折叠 ====================
" :setlocal foldmethod=manual 手动定义折叠，也可按文件选择以下方式。
" indent 按缩进层级折叠，syntax 按语法折叠，expr 按表达式折叠。
" diff 折叠对比时未修改的内容，marker 根据文件中的标记折叠。
" foldcolumn=0 隐藏左侧折叠列。:setlocal foldcolumn=2 可显示折叠标记。
" :setlocal nofoldenable 暂停折叠，:setlocal foldenable 恢复。
" 手动折叠。zf 创建，zo 展开，zc 关闭。离开折叠区域后按层级自动关闭。
if has('folding')
  set foldenable foldmethod=manual foldcolumn=0 foldlevel=3 foldclose=all
  " 如需用空格切换折叠，取消下一行的注释。
  " nnoremap <Space> za
endif

" ==================== 鼠标、复制与粘贴 ====================
" 只在回车提示时接管鼠标，平时保留终端原生框选和复制。
if has('mouse')
  set mouse=r
endif
set selection=exclusive selectmode=mouse,key
" 有图形剪贴板时共享选择内容，纯 SSH 终端无需安装图形组件。
if has('clipboard') && (has('gui_running') || !empty($DISPLAY) || !empty($WAYLAND_DISPLAY))
  set clipboard+=unnamed
endif
" 粘贴多行出现错位时按 F9，粘贴完成后再按一次。
if exists('+pastetoggle')
  set pastetoggle=<F9>
endif

" ==================== 文件类型和智能补全 ====================
" 启用文件类型检测、插件及缩进规则。未知文件不强制识别成 txt。
filetype plugin indent on
augroup SysNestIndent
  autocmd!
  autocmd FileType c,cpp,java setlocal cindent
  autocmd FileType make setlocal noexpandtab
augroup END
if has('syntax')
  syntax enable
  highlight Search ctermbg=black ctermfg=white guifg=white guibg=black
  highlight CursorLine guibg=#00ff00
  highlight CursorColumn guibg=#00ff00
endif
" 增强命令行补全。插入模式下保留最长公共前缀、预览和候选菜单。
set wildmenu
set completeopt=longest,preview,menu
if v:version >= 902
  " Vim 9.2 的插入补全支持模糊匹配。命令行也用弹出菜单，仍保留通配符匹配。
  set completeopt+=fuzzy
  set wildoptions+=pum
endif

" ==================== 可选的 Shell 脚本头 ====================
" 仅在新建且内容为空的 .sh 缓冲区插入，不自动写盘，不修改已有文件。
function! s:ShellHeader() abort
  if !g:sysnest_shell_header || &l:buftype !=# '' || !&l:modifiable
        \ || line('$') != 1 || getline(1) !=# ''
    return
  endif
  let author = empty(g:sysnest_header_author) ? $USER : g:sysnest_header_author
  let header = ['#!/bin/bash', '#Author:' . author]
  if !empty(g:sysnest_header_blog)
    call add(header, '#Blog:' . g:sysnest_header_blog)
  endif
  call extend(header, ['#Time:' . strftime('%F %T'), '#Name:' . expand('%:t'),
        \ '#Version:V1.0', '#Description:', ''])
  call setline(1, map(header, 'substitute(v:val, "[[:cntrl:]]", " ", "g")'))
  call cursor(len(header), 1)
endfunction
augroup SysNestHeader
  autocmd!
  autocmd BufNewFile *.sh call <SID>ShellHeader()
augroup END
