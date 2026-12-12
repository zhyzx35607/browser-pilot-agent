"""Inspect a rendered page for common, actionable accessibility problems."""

from __future__ import annotations

from playwright.sync_api import Page


def check_page(page: Page) -> list[dict[str, str]]:
    """Return accessibility findings for the current page DOM.

    This is a small browser-side heuristic check, not a full WCAG audit. In
    particular, contrast is estimated from computed solid colors and does not
    account for background images, gradients, or every compositing effect.
    """
    findings: list[dict[str, str]] = page.evaluate(
        r"""() => {
          const issues = [];
          const severity = { critical: '紧急', serious: '严重', moderate: '警告', minor: '提示' };
          const visible = el => {
            if (!el || el.closest('[aria-hidden="true"]')) return false;
            const style = getComputedStyle(el);
            return style.display !== 'none' && style.visibility !== 'hidden' &&
              Number(style.opacity || 1) > 0 && el.getClientRects().length > 0;
          };
          const clean = value => (value || '').replace(/\s+/g, ' ').trim();
          const cssEscape = value => window.CSS?.escape ? CSS.escape(value) :
            String(value).replace(/[^a-zA-Z0-9_-]/g, ch => `\\${ch}`);
          const selectorFor = el => {
            if (el.id && document.querySelectorAll(`#${cssEscape(el.id)}`).length === 1) {
              return `#${cssEscape(el.id)}`;
            }
            const parts = [];
            let node = el;
            while (node && node.nodeType === 1 && node !== document.documentElement) {
              let part = node.localName;
              if (node.id && document.querySelectorAll(`#${cssEscape(node.id)}`).length === 1) {
                parts.unshift(`#${cssEscape(node.id)}`);
                break;
              }
              const siblings = node.parentElement ?
                Array.from(node.parentElement.children).filter(item => item.localName === node.localName) : [];
              if (siblings.length > 1) part += `:nth-of-type(${siblings.indexOf(node) + 1})`;
              parts.unshift(part);
              node = node.parentElement;
            }
            return parts.join(' > ') || el.localName;
          };
          const shortText = (value, limit = 100) => {
            const text = clean(value);
            return text.length > limit ? `${text.slice(0, limit - 1)}…` : text;
          };
          const regionNames = {
            header: '页眉',
            nav: '导航区',
            main: '主内容区',
            aside: '侧边栏',
            footer: '页脚',
            article: '文章区',
            section: '内容区',
          };
          const landmarkRoles = {
            banner: '页眉',
            navigation: '导航区',
            main: '主内容区',
            complementary: '侧边栏',
            contentinfo: '页脚',
            article: '文章区',
            region: '内容区'
          };
          const regionFor = el => {
            let node = el;
            while (node && node.nodeType === 1) {
              const ariaLabel = clean(node.getAttribute('aria-label'));
              const labelledBy = clean(node.getAttribute('aria-labelledby')).split(/\s+/)
                .filter(Boolean)
                .map(id => clean(document.getElementById(id)?.textContent))
                .filter(Boolean)
                .join(' ');
              const accessibleLabel = ariaLabel || labelledBy;
              const role = clean(node.getAttribute('role')).toLowerCase().split(/\s+/)
                .find(value => Object.prototype.hasOwnProperty.call(landmarkRoles, value));
              const roleType = role === 'region' && !accessibleLabel ? '' : role;
              const tag = node.localName === 'section'
                ? (accessibleLabel ? 'section' : '')
                : Object.prototype.hasOwnProperty.call(regionNames, node.localName) ? node.localName : '';
              const type = roleType || tag;
              if (type) {
                const id = clean(node.id);
                const label = type in regionNames ? regionNames[type] : landmarkRoles[type];
                const identifier = accessibleLabel
                  ? `（${shortText(accessibleLabel, 60)}）`
                  : id ? `（#${shortText(id, 60)}）` : '';
                return { region: selectorFor(node), region_label: `${label}${identifier}` };
              }
              node = node.parentElement;
            }
            return { region: 'body', region_label: '页面主体' };
          };
          const elementName = el => {
            const tag = el.localName;
            const type = el.getAttribute('type');
            const text = shortText(el.innerText || el.value || el.getAttribute('aria-label') || '');
            return `<${tag}${type ? ` type="${type}"` : ''}>${text ? ` ${JSON.stringify(text)}` : ''}`;
          };
          const add = (el, id, label, level, detail, help) => {
            const region = regionFor(el);
            issues.push({
              severity: level,
              severity_label: severity[level],
              issue: id,
              label,
              selector: el ? selectorFor(el) : 'html',
              element: el ? elementName(el) : '<html>',
              region: region.region,
              region_label: region.region_label,
              detail,
              help
            });
          };
          const hasReferenceText = el => {
            const ids = clean(el.getAttribute('aria-labelledby')).split(' ').filter(Boolean);
            return ids.some(id => clean(document.getElementById(id)?.innerText ||
              document.getElementById(id)?.textContent));
          };
          const hasAccessibleName = el => {
            if (clean(el.getAttribute('aria-label')) || hasReferenceText(el) || clean(el.title)) return true;
            if (el.labels && Array.from(el.labels).some(label => clean(label.innerText || label.textContent))) return true;
            if (['button', 'a', 'summary'].includes(el.localName) && clean(el.innerText)) return true;
            if (el.localName === 'input') {
              const type = (el.getAttribute('type') || 'text').toLowerCase();
              if (['submit', 'reset', 'button'].includes(type) && clean(el.value)) return true;
              if (type === 'image' && clean(el.alt)) return true;
            }
            if (el.querySelector('img[alt]:not([alt=""])')) return true;
            return false;
          };

          for (const image of document.querySelectorAll('img:not([alt])')) {
            if (visible(image)) add(image, 'missing-image-alt', '图片缺少替代文本', 'serious',
              '屏幕阅读器无法获知图片内容。', '为有意义的图片添加准确的 alt；纯装饰图片使用 alt=""。');
          }

          const controls = document.querySelectorAll(
            'input:not([type="hidden"]), textarea, select, button, [role="button"], [role="checkbox"], [role="radio"], [role="switch"]'
          );
          for (const control of controls) {
            if (!visible(control) || control.disabled || control.getAttribute('aria-hidden') === 'true') continue;
            if (!hasAccessibleName(control)) add(control, 'unnamed-control', '控件缺少可访问名称', 'serious',
              '此控件没有可供辅助技术识别的名称。', '添加关联的 <label>，或提供准确的 aria-label / aria-labelledby。');
          }

          for (const link of document.querySelectorAll('a[href]')) {
            if (!visible(link)) continue;
            if (!hasAccessibleName(link)) add(link, 'unnamed-link', '链接缺少可访问名称', 'moderate',
              '链接没有可识别的文字或替代文本。', '为链接添加描述目的的文字，或使用 aria-label。');
          }

          const parseColor = value => {
            const match = value.match(/rgba?\(([^)]+)\)/i);
            if (!match) return null;
            const values = match[1].replace(/\//g, ' ').split(/[ ,]+/).filter(Boolean);
            if (values.length < 3) return null;
            const channel = part => part.endsWith('%') ? parseFloat(part) * 2.55 : parseFloat(part);
            return [channel(values[0]), channel(values[1]), channel(values[2]),
              values[3] === undefined ? 1 : (values[3].endsWith('%') ? parseFloat(values[3]) / 100 : parseFloat(values[3]))];
          };
          const blend = (top, bottom) => top.map((value, index) => index < 3 ?
            value * top[3] + bottom[index] * (1 - top[3]) : 1);
          const backgroundAt = el => {
            let color = [255, 255, 255, 1];
            const ancestors = [];
            let node = el;
            while (node && node.nodeType === 1) {
              ancestors.push(node);
              node = node.parentElement;
            }
            for (const ancestor of ancestors.reverse()) {
              const style = getComputedStyle(ancestor);
              if (style.backgroundImage && style.backgroundImage !== 'none') return null;
              const parsed = parseColor(style.backgroundColor);
              if (parsed && parsed[3] > 0) color = blend(parsed, color);
            }
            return color;
          };
          const luminance = color => {
            const channels = color.slice(0, 3).map(value => {
              const normalized = value / 255;
              return normalized <= 0.04045 ? normalized / 12.92 : ((normalized + 0.055) / 1.055) ** 2.4;
            });
            return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
          };
          for (const el of document.querySelectorAll('body *')) {
            if (!visible(el) || !Array.from(el.childNodes).some(node => node.nodeType === 3 && clean(node.nodeValue))) continue;
            const foreground = parseColor(getComputedStyle(el).color);
            const background = backgroundAt(el);
            if (!foreground || !background) continue;
            const blendedForeground = blend(foreground, background);
            const light = Math.max(luminance(blendedForeground), luminance(background));
            const dark = Math.min(luminance(blendedForeground), luminance(background));
            const ratio = (light + 0.05) / (dark + 0.05);
            const style = getComputedStyle(el);
            const largeText = parseFloat(style.fontSize) >= 24 ||
              (parseFloat(style.fontSize) >= 18.67 && (style.fontWeight === 'bold' || Number(style.fontWeight) >= 700));
            const required = largeText ? 3 : 4.5;
            if (ratio < required) add(el, 'low-contrast', '文字与背景对比度不足', ratio < 3 ? 'serious' : 'moderate',
              `估算对比度为 ${ratio.toFixed(2)}:1，低于 ${required}:1 的建议阈值。`,
              '提高文字与背景的颜色对比度；渐变、图片背景及透明叠加可能需要人工复核。');
          }

          const html = document.documentElement;
          if (!clean(html.getAttribute('lang'))) add(html, 'missing-language', '页面未声明语言', 'moderate',
            'HTML 根元素没有有效的 lang 属性。', '在 <html> 上设置页面主要语言，例如 lang="zh-CN"。');
          if (!clean(document.title)) add(html, 'missing-title', '页面缺少标题', 'moderate',
            '浏览器标签页和辅助技术无法获得有意义的页面标题。', '提供简洁且能描述当前页面内容的 <title>。');
          if (!document.querySelector('main, [role="main"]')) add(html, 'missing-main-landmark', '页面缺少主内容区域', 'minor',
            '页面没有 main 主内容地标。', '用 <main> 标记页面的主要内容区域。');

          let previous = 0;
          for (const heading of document.querySelectorAll('h1, h2, h3, h4, h5, h6')) {
            if (!visible(heading)) continue;
            const current = Number(heading.localName.slice(1));
            if (previous && current > previous + 1) add(heading, 'heading-order', '标题层级跳跃', 'moderate',
              `标题从 H${previous} 跳到了 H${current}。`, '按内容层级依次使用标题标签，避免跳过中间级别。');
            previous = current;
          }
          return issues;
        }"""
    )
    return findings
