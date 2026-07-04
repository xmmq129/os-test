import os
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
import struct
import time
import re

# ====================== 文件系统常量定义 ======================
BLOCK_SIZE = 512
TOTAL_BLOCKS = 128
FAT_START_BLOCK = 1
FAT_BLOCK_COUNT = 2
ROOT_START_BLOCK = 3
ROOT_BLOCK_COUNT = 4
DATA_START_BLOCK = FAT_START_BLOCK + FAT_BLOCK_COUNT + ROOT_BLOCK_COUNT
DISK_FILE = "disk.img"
FAT_EOF = 0xFFF
FAT_FREE = 0

# 目录项固定32字节结构
DIR_ENTRY_SIZE = 32
# 合法文件名正则：仅大小写字母、数字、单个英文小数点
NAME_PATTERN = re.compile(r'^[A-Z0-9\.]{1,11}$')

class DirEntry:
    """目录项类，模拟FAT目录项"""
    def __init__(self):
        self.name = "        "    # 8主文件名
        self.ext = "   "          # 3后缀
        self.attr = 0             # 0普通文件, 1目录
        self.first_cluster = 0    # 首块号
        self.size = 0             # 文件大小
        self.deleted = False      # 删除标记

    def get_full_name(self):
        name = self.name.strip()
        ext = self.ext.strip()
        if ext:
            return f"{name}.{ext}"
        return name

    def set_name(self, fullname):
        """拆分8.3文件名，支持数字、字母"""
        fullname = fullname.upper().strip()
        if "." in fullname:
            n, e = fullname.split(".", 1)
            self.name = n.ljust(8)[:8]
            self.ext = e.ljust(3)[:3]
        else:
            self.name = fullname.ljust(8)[:8]
            self.ext = "   "

class FatFileSystem:
    def __init__(self):
        self.disk_fd = None
        self.fat = [FAT_FREE] * TOTAL_BLOCKS  # FAT数组，模拟FAT表内存缓存
        self.root_dir_entries = []           # 根目录项列表
        self.init_disk()

    def init_disk(self):
        """创建/初始化磁盘镜像文件"""
        if not os.path.exists(DISK_FILE):
            with open(DISK_FILE, "wb") as f:
                f.write(b"\x00" * BLOCK_SIZE * TOTAL_BLOCKS)
        self.disk_fd = open(DISK_FILE, "r+b")
        self.load_fat()
        self.load_root_dir()

    def close(self):
        """关闭磁盘文件"""
        if self.disk_fd:
            self.save_fat()
            self.save_root_dir()
            self.disk_fd.close()

    # ---------------- FAT表读写 ----------------
    def load_fat(self):
        self.disk_fd.seek(FAT_START_BLOCK * BLOCK_SIZE)
        fat_data = self.disk_fd.read(FAT_BLOCK_COUNT * BLOCK_SIZE)
        for i in range(TOTAL_BLOCKS):
            if i*2 + 1 < len(fat_data):
                val = struct.unpack_from("<H", fat_data, i*2)[0]
                self.fat[i] = val

    def save_fat(self):
        fat_data = b""
        for val in self.fat:
            fat_data += struct.pack("<H", val)
        fat_data = fat_data.ljust(FAT_BLOCK_COUNT * BLOCK_SIZE, b"\x00")
        self.disk_fd.seek(FAT_START_BLOCK * BLOCK_SIZE)
        self.disk_fd.write(fat_data)

    # ---------------- 磁盘块操作 ----------------
    def read_block(self, block_num):
        self.disk_fd.seek(block_num * BLOCK_SIZE)
        return self.disk_fd.read(BLOCK_SIZE)

    def write_block(self, block_num, data):
        data = data.ljust(BLOCK_SIZE, b"\x00")[:BLOCK_SIZE]
        self.disk_fd.seek(block_num * BLOCK_SIZE)
        self.disk_fd.write(data)

    # ---------------- 空闲块分配/释放 ----------------
    def alloc_block(self):
        """分配一个空闲数据块"""
        for i in range(DATA_START_BLOCK, TOTAL_BLOCKS):
            if self.fat[i] == FAT_FREE:
                self.fat[i] = FAT_EOF
                self.save_fat()
                return i
        return -1  # 磁盘满

    def free_chain(self, start_block):
        """释放整条块链表"""
        cur = start_block
        while cur != FAT_EOF and cur != 0:
            nxt = self.fat[cur]
            self.fat[cur] = FAT_FREE
            cur = nxt
        self.save_fat()

    def extend_chain(self, start_block):
        """给文件链表追加一块"""
        new_blk = self.alloc_block()
        if new_blk == -1:
            return -1
        cur = start_block
        while self.fat[cur] != FAT_EOF:
            cur = self.fat[cur]
        self.fat[cur] = new_blk
        self.fat[new_blk] = FAT_EOF
        self.save_fat()
        return new_blk

    # ---------------- 根目录读写 ----------------
    def load_root_dir(self):
        self.root_dir_entries.clear()
        dir_data = b""
        for b in range(ROOT_START_BLOCK, ROOT_START_BLOCK + ROOT_BLOCK_COUNT):
            dir_data += self.read_block(b)
        for offset in range(0, len(dir_data), DIR_ENTRY_SIZE):
            chunk = dir_data[offset:offset+DIR_ENTRY_SIZE]
            if chunk[0] == 0x00:
                break
            entry = DirEntry()
            # 修复：数字字母正常解码，不丢失
            entry.name = chunk[0:8].decode("ascii", errors="replace")
            entry.ext = chunk[8:11].decode("ascii", errors="replace")
            entry.attr = chunk[11]
            entry.first_cluster = struct.unpack_from("<H", chunk, 26)[0]
            entry.size = struct.unpack_from("<I", chunk, 28)[0]
            if chunk[0] == 0xE5:
                entry.deleted = True
            self.root_dir_entries.append(entry)

    def save_root_dir(self):
        dir_data = b""
        for entry in self.root_dir_entries:
            buf = bytearray(DIR_ENTRY_SIZE)
            # 数字字母正常编码写入磁盘
            buf[0:8] = entry.name.encode("ascii", errors="replace")
            buf[8:11] = entry.ext.encode("ascii", errors="replace")
            buf[11] = entry.attr
            struct.pack_into("<H", buf, 26, entry.first_cluster)
            struct.pack_into("<I", buf, 28, entry.size)
            if entry.deleted:
                buf[0] = 0xE5
            dir_data += bytes(buf)
        dir_data = dir_data.ljust(ROOT_BLOCK_COUNT * BLOCK_SIZE, b"\x00")
        pos = 0
        for b in range(ROOT_START_BLOCK, ROOT_START_BLOCK + ROOT_BLOCK_COUNT):
            self.write_block(b, dir_data[pos:pos+BLOCK_SIZE])
            pos += BLOCK_SIZE

    # 新增：名称合法性校验
    def check_name_valid(self, name):
        name = name.strip().upper()
        if len(name) == 0:
            return False, "名称不能为空"
        if name.count(".") > 1:
            return False, "仅允许一个小数点（8.3格式）"
        if not NAME_PATTERN.match(name):
            return False, "名称仅允许数字、大小写字母、单个英文小数点"
        return True, ""

    # ---------------- 文件系统操作API ----------------
    def create_file(self, filename):
        valid, msg = self.check_name_valid(filename)
        if not valid:
            return False, msg
        filename = filename.strip()
        for e in self.root_dir_entries:
            if not e.deleted and e.get_full_name() == filename.upper():
                return False, "文件已存在"
        blk = self.alloc_block()
        if blk == -1:
            return False, "磁盘空间不足"
        entry = DirEntry()
        entry.set_name(filename)
        entry.attr = 0
        entry.first_cluster = blk
        entry.size = 0
        self.root_dir_entries.append(entry)
        self.save_root_dir()
        return True, f"文件 {filename} 创建成功，首块:{blk}"

    def create_dir(self, dirname):
        valid, msg = self.check_name_valid(dirname)
        if not valid:
            return False, msg
        dirname = dirname.strip()
        for e in self.root_dir_entries:
            if not e.deleted and e.get_full_name() == dirname.upper():
                return False, "目录已存在"
        blk = self.alloc_block()
        if blk == -1:
            return False, "磁盘空间不足"
        entry = DirEntry()
        entry.set_name(dirname)
        entry.attr = 1
        entry.first_cluster = blk
        entry.size = 0
        self.root_dir_entries.append(entry)
        self.save_root_dir()
        return True, f"目录 {dirname} 创建成功，首块:{blk}"

    def delete_item(self, name):
        name = name.strip().upper()
        target = None
        for e in self.root_dir_entries:
            if not e.deleted and e.get_full_name() == name:
                target = e
                break
        if not target:
            return False, "不存在该文件/目录"
        self.free_chain(target.first_cluster)
        target.deleted = True
        self.save_root_dir()
        return True, f"{name} 删除完成，已释放所有占用磁盘块"

    def copy_file(self, src_name, dst_name):
        src_name = src_name.strip().upper()
        dst_name = dst_name.strip()
        valid, msg = self.check_name_valid(dst_name)
        if not valid:
            return False, msg
        # 查找源文件
        src = None
        for e in self.root_dir_entries:
            if not e.deleted and e.get_full_name() == src_name and e.attr == 0:
                src = e
        if not src:
            return False, "源文件不存在或不是文件"
        for e in self.root_dir_entries:
            if not e.deleted and e.get_full_name() == dst_name.upper():
                return False, "目标文件已存在"
        # 复制块链表
        new_start = self.alloc_block()
        cur_src = src.first_cluster
        cur_dst = new_start
        while cur_src != FAT_EOF:
            next_src = self.fat[cur_src]
            if next_src != FAT_EOF:
                new_blk = self.alloc_block()
                self.fat[cur_dst] = new_blk
                cur_dst = new_blk
            cur_src = next_src
        self.fat[cur_dst] = FAT_EOF
        # 新建目录项
        entry = DirEntry()
        entry.set_name(dst_name)
        entry.attr = 0
        entry.first_cluster = new_start
        entry.size = src.size
        self.root_dir_entries.append(entry)
        self.save_root_dir()
        return True, f"复制完成 {src_name} -> {dst_name}"

    def get_file_blocks(self, filename):
        filename = filename.strip().upper()
        for e in self.root_dir_entries:
            if not e.deleted and e.get_full_name() == filename:
                blocks = []
                cur = e.first_cluster
                while cur != FAT_EOF:
                    blocks.append(cur)
                    cur = self.fat[cur]
                return blocks
        return []

# ====================== GUI图形界面类 ======================
class FsGui:
    def __init__(self, root, fs):
        self.root = root
        self.fs = fs
        self.selected_item = None

        # 左右分栏
        paned = ttk.PanedWindow(root, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        # 左侧：目录树
        left_frame = ttk.Frame(paned, width=220)
        paned.add(left_frame, weight=1)
        ttk.Label(left_frame, text="根目录文件列表", font=("SimHei",12)).pack()
        self.tree = ttk.Treeview(left_frame)
        self.tree.heading("#0", text="名称")
        self.tree.pack(fill=tk.BOTH, expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.on_tree_select)

        # 右侧：画布+操作区
        right_frame = ttk.Frame(paned)
        paned.add(right_frame, weight=3)

        # 磁盘块画布【修改1：取消固定高度，fill填充垂直空间】
        ttk.Label(right_frame, text="磁盘块可视化（绿空闲/红占用/黄选中文件）", font=("SimHei",11)).pack()
        self.canvas = tk.Canvas(right_frame, bg="white")
        # 垂直+水平双向填充，占满红色框区域
        self.canvas.pack(fill=tk.BOTH, expand=True, pady=3)
        # 窗口缩放时自动重绘磁盘块
        self.canvas.bind("<Configure>", self.draw_disk_blocks)

        # 操作按钮行
        btn_frame = ttk.Frame(right_frame)
        btn_frame.pack(pady=4)
        ttk.Button(btn_frame, text="新建文件", command=self.create_file_win).grid(row=0,column=0,padx=2)
        ttk.Button(btn_frame, text="新建目录", command=self.create_dir_win).grid(row=0,column=1,padx=2)
        ttk.Button(btn_frame, text="删除选中", command=self.delete_selected).grid(row=0,column=2,padx=2)
        ttk.Button(btn_frame, text="复制文件", command=self.copy_file_win).grid(row=0,column=3,padx=2)
        ttk.Button(btn_frame, text="刷新视图", command=self.refresh_all).grid(row=0,column=4,padx=2)

        # 日志输出
        ttk.Label(right_frame, text="操作日志：").pack()
        self.log_text = scrolledtext.ScrolledText(right_frame, height=8)
        self.log_text.pack(fill=tk.BOTH, expand=True)

        self.refresh_all()

    def log(self, msg):
        t = time.strftime("%H:%M:%S")
        self.log_text.insert(tk.END, f"[{t}] {msg}\n")
        self.log_text.see(tk.END)

    def refresh_tree(self):
        self.tree.delete(*self.tree.get_children())
        for entry in self.fs.root_dir_entries:
            if entry.deleted:
                continue
            name = entry.get_full_name()
            if entry.attr == 1:
                tag = "dir"
                icon = "📁"
            else:
                tag = "file"
                icon = "📄"
            self.tree.insert("", tk.END, text=f"{icon} {name}", tags=(tag,))

    def draw_disk_blocks(self, event=None):
        self.canvas.delete("all")
        # 获取画布实际宽高（红色框可用区域）
        canvas_w = self.canvas.winfo_width()
        canvas_h = self.canvas.winfo_height()
        per_row = 16
        gap = 2
        # 计算方块尺寸，自适应填满画布
        cell_w = (canvas_w - gap * (per_row - 1)) / per_row
        row_count = TOTAL_BLOCKS // per_row
        cell_h = (canvas_h - gap * (row_count - 1)) / row_count

        selected_blocks = []
        if self.selected_item:
            selected_blocks = self.fs.get_file_blocks(self.selected_item)

        for blk in range(TOTAL_BLOCKS):
            row = blk // per_row
            col = blk % per_row
            x1 = col * (cell_w + gap)
            y1 = row * (cell_h + gap)
            x2 = x1 + cell_w
            y2 = y1 + cell_h
            # 判断块颜色
            if blk in selected_blocks:
                color = "#FFEE00"
            elif self.fs.fat[blk] != FAT_FREE:
                color = "#ff6666"
            else:
                color = "#88dd88"
            self.canvas.create_rectangle(x1,y1,x2,y2,fill=color,outline="black")
            self.canvas.create_text((x1+x2)/2, (y1+y2)/2, text=str(blk), font=("Arial", int(cell_h*0.35)))

    def refresh_all(self):
        self.refresh_tree()
        self.draw_disk_blocks()

    def on_tree_select(self, event):
        sel = self.tree.selection()
        if not sel:
            self.selected_item = None
            self.draw_disk_blocks()
            return
        item = self.tree.item(sel[0])["text"]
        self.selected_item = item.split(" ",1)[1]
        self.log(f"选中：{self.selected_item}，占用块：{self.fs.get_file_blocks(self.selected_item)}")
        self.draw_disk_blocks()

    def create_file_win(self):
        win = tk.Toplevel(self.root)
        win.title("新建文件")
        ttk.Label(win, text="文件名(数字/字母，支持8.3格式)：").grid(row=0,column=0,padx=5,pady=5)
        entry = ttk.Entry(win)
        entry.grid(row=0,column=1,padx=5,pady=5)
        def ok():
            name = entry.get()
            suc, msg = self.fs.create_file(name)
            self.log(msg)
            self.refresh_all()
            win.destroy()
        ttk.Button(win, text="确定", command=ok).grid(row=1,column=0,columnspan=2,pady=5)

    def create_dir_win(self):
        win = tk.Toplevel(self.root)
        win.title("新建目录")
        ttk.Label(win, text="目录名(数字/字母)：").grid(row=0,column=0,padx=5,pady=5)
        entry = ttk.Entry(win)
        entry.grid(row=0,column=1,padx=5,pady=5)
        def ok():
            name = entry.get()
            suc, msg = self.fs.create_dir(name)
            self.log(msg)
            self.refresh_all()
            win.destroy()
        ttk.Button(win, text="确定", command=ok).grid(row=1,column=0,columnspan=2,pady=5)

    def delete_selected(self):
        if not self.selected_item:
            messagebox.showwarning("提示", "请先在左侧选中文件/目录")
            return
        suc, msg = self.fs.delete_item(self.selected_item)
        self.log(msg)
        self.selected_item = None
        self.refresh_all()

    def copy_file_win(self):
        win = tk.Toplevel(self.root)
        win.title("复制文件")
        ttk.Label(win, text="源文件名：").grid(row=0,column=0,padx=3,pady=3)
        src_e = ttk.Entry(win)
        src_e.grid(row=0,column=1,padx=3,pady=3)
        ttk.Label(win, text="目标文件名：").grid(row=1,column=0,padx=3,pady=3)
        dst_e = ttk.Entry(win)
        dst_e.grid(row=1,column=1,padx=3,pady=3)
        def ok():
            s = src_e.get()
            d = dst_e.get()
            suc, msg = self.fs.copy_file(s, d)
            self.log(msg)
            self.refresh_all()
            win.destroy()
        ttk.Button(win, text="复制", command=ok).grid(row=2,column=0,columnspan=2,pady=4)

# ====================== 程序入口 ======================
if __name__ == "__main__":
    # 旧磁盘镜像存在会缓存旧数据，删除重建避免异常
    if os.path.exists(DISK_FILE):
        os.remove(DISK_FILE)
    fs = FatFileSystem()
    main_root = tk.Tk()
    main_root.title("FAT文件系统模拟器")
    main_root.geometry("1080x600")
    app = FsGui(main_root, fs)
    try:
        main_root.mainloop()
    finally:
        fs.close()
        print("磁盘镜像已保存，程序正常退出")