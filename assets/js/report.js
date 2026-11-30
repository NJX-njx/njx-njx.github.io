// Charts read these theme colors synchronously at startup.
(function () {
    const root = document.documentElement;
    let saved;
    try {
        saved = localStorage.getItem('pref-theme');
    } catch (_) {
        // 禁用站点存储时仍须初始化图表颜色和主题按钮。
    }
    const validTheme = value => value === 'light' || value === 'dark';
    const pageTheme = new URL(location.href).searchParams.get('report-theme');
    const preference = validTheme(pageTheme) ? pageTheme : saved;
    const dark = validTheme(preference)
        ? preference === 'dark'
        : matchMedia('(prefers-color-scheme: dark)').matches;
    root.dataset.theme = dark ? 'dark' : 'light';

    const probe = document.createElement('canvas').getContext('2d');

    function toHex(color) {
        probe.fillStyle = '#000000';
        probe.fillStyle = color;
        return probe.fillStyle;
    }

    window.RS = function (name) {
        return getComputedStyle(root).getPropertyValue(name).trim();
    };

    window.RC = function (name) {
        return toHex(window.RS(name));
    };

    // Mix fixed colors toward white for contrast on dark backgrounds.
    window.RD = function (hex) {
        if (!dark) return hex;
        const value = parseInt(toHex(hex).slice(1), 16);
        const channels = [value >> 16, (value >> 8) & 255, value & 255]
            .map((channel) => Math.round(channel + (255 - channel) * 0.4));
        return `#${channels.map((channel) => channel.toString(16).padStart(2, '0')).join('')}`;
    };

    window.RA = function (color, alpha) {
        const value = parseInt((color.startsWith('--') ? window.RC(color) : window.RD(color)).slice(1), 16);
        return `rgba(${value >> 16},${(value >> 8) & 255},${value & 255},${alpha})`;
    };

    function initHeader() {
        const bar = document.getElementById('njx-bar');
        bar.querySelector('.theme-toggle').addEventListener('click', () => {
            const next = dark ? 'light' : 'dark';
            const url = new URL(location.href);
            try {
                localStorage.setItem('pref-theme', next);
                if (localStorage.getItem('pref-theme') !== next) throw new Error('主题未保存');
                url.searchParams.delete('report-theme');
            } catch (_) {
                // Keep the chosen theme across the reload when storage is blocked.
                url.searchParams.set('report-theme', next);
            }
            if (url.href === location.href) location.reload();
            else location.replace(url.href);
        });

        const subnav = document.querySelector('#chap-nav, #era-rail');
        const updateOffset = () => {
            root.style.setProperty('--report-header-height', `${bar.getBoundingClientRect().height}px`);
            root.style.setProperty('--report-subnav-height', `${subnav?.getBoundingClientRect().height || 0}px`);
        };
        updateOffset();
        window.addEventListener('resize', updateOffset);
        if (window.ResizeObserver) {
            const observer = new ResizeObserver(updateOffset);
            observer.observe(bar);
            if (subnav) observer.observe(subnav);
        }
    }

    document.addEventListener('DOMContentLoaded', initHeader);
})();
