GDUTgrabber — 便携版（tar.gz）
================================

本压缩包是 PyInstaller 打出的 one-folder 版本，解压后直接运行目录里的
`GDUTgrabber` 即可（不要只复制可执行文件，`_internal/` 必须与它放在一起）。
更推荐使用同版本的 `.deb` 安装包，它会自动声明并安装全部运行时依赖。

支持范围
--------
Ubuntu 24.04+ / Debian 13+（x86_64）。更旧的发行版（如 Ubuntu 22.04、
Debian 12）的 GLib/GTK 版本过旧，不在支持范围内。

运行时依赖
----------
应用使用系统的 GTK 3、WebKitGTK 4.1 与 GLib/GObject Introspection 运行，
安装包本身不携带这些系统库（只携带 Python、PyGObject 绑定和 typelib 描述）。
在 Debian/Ubuntu 上安装以下运行时包即可（`.deb` 已自动处理）：

    sudo apt-get install -y \
      libgtk-3-0t64 libwebkit2gtk-4.1-0 libsoup-3.0-0 \
      libglib2.0-0t64 libgirepository-2.0-0 libffi8 libcairo2 \
      gir1.2-gtk-3.0 gir1.2-webkit2-4.1 gir1.2-soup-3.0

说明：Ubuntu 24.04 与 Debian 13 上 GTK 3 / GLib 的二进制包名带有 `t64` 后缀
（`libgtk-3-0t64`、`libglib2.0-0t64`）；它们同时提供 `libgtk-3-0`、`libglib2.0-0`
虚拟包。若上面的某个名字在你的系统上不存在，可尝试不带 `t64` 的名字（或相反）。

可选组件：
  * gnome-keyring（或其它实现了 Secret Service 的密钥环）：用于保存密码；
    没有它时，密码只在本次运行期间保留在内存中。
  * xdg-utils：用于“打开日志目录 / 打开链接”等调用系统文件管理器或浏览器的功能。

运行
----
    ./GDUTgrabber

若提示缺少 WebKitGTK / GTK 库或“Namespace WebKit2 not available”，请先按上面的
列表安装对应包（重点检查 gir1.2-webkit2-4.1 与 libwebkit2gtk-4.1-0）。

卸载
----
直接删除解压出来的整个目录即可。

许可证
------
GDUTgrabber 以 GNU AGPL-3.0-only 许可发布，基于 GDUTCourseGrabber 二改。
完整许可证见随附的 LICENSE 文件；源代码：https://github.com/Oblivionis7999/GDUTgrabber
