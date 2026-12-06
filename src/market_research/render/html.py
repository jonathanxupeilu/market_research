"""把一个 Report 渲染成单页。

三条原则：
1. 一屏一个维度，不是一个维度一小节 —— 页面按「看什么」排，不按「写了几段」排。
2. 默认只给结论，细节收起来。五力、画布点开才展开，来源整块折叠。
3. 同一份 HTML 兼顾屏幕与 A4：屏幕是暗色界面，打印自动切成浅色并展开全部细节。
   不写两套模板 —— 两套模板迟早会不一致，而不一致的那一套通常是给人看的那套。
"""

from __future__ import annotations

import re
from datetime import date
from html import escape

from .models import FinanceView, Report, Section, StageView, TierView

STALE_AFTER_YEARS = 2

STAGE_EN = {
    "导入期": "Introduction",
    "成长期": "Growth",
    "成熟期": "Maturity",
    "衰退期": "Decline",
    "无法判定": "Undetermined",
}

FORCE_EN = {
    "供应商议价能力": "Supplier Power",
    "购买者议价能力": "Buyer Power",
    "新进入者威胁": "New Entrants",
    "替代品威胁": "Substitutes",
    "同业竞争强度": "Rivalry",
}

CANVAS_EN = {
    "关键合作方": "Key Partners",
    "关键业务": "Key Activities",
    "核心资源": "Key Resources",
    "价值主张": "Value Propositions",
    "客户关系": "Customer Relations",
    "渠道通路": "Channels",
    "客户细分": "Customer Segments",
    "成本结构": "Cost Structure",
    "收入来源": "Revenue Streams",
}

# 画布按经典九宫排，不按阅读顺序排 —— 九宫本身就是这张图的含义。
CANVAS_AREA = {
    "关键合作方": "kp",
    "关键业务": "ka",
    "核心资源": "kr",
    "价值主张": "vp",
    "客户关系": "cr",
    "渠道通路": "ch",
    "客户细分": "cs",
    "成本结构": "co",
    "收入来源": "rv",
}

STATUS_TAG = {
    "无公开信息": "无公开信息",
    "不适用": "不适用",
    "未做实测": "未做实测",
}

FONT_SANS = (
    '-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB",'
    '"Microsoft YaHei",sans-serif'
)
FONT_MONO = 'ui-monospace,SFMono-Regular,"JetBrains Mono","Cascadia Mono",Menlo,Consolas,monospace'

CSS = """
:root{
  --bg:#06070a;--ink:#e9eef7;--body:#cfd8e6;--dim:#98a3b6;--mute:#5d6879;
  --line:rgba(255,255,255,.075);--line2:rgba(255,255,255,.16);
  --acc:#3ee0b8;--acc2:#6b9bff;--warm:#f2c46b;
  --panel:linear-gradient(180deg,rgba(255,255,255,.032),rgba(255,255,255,.006));
}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--ink);font:400 15px/1.9 @SANS@;
  -webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility;overflow-x:hidden}
::selection{background:rgba(62,224,184,.28)}
a{color:inherit}
button{font:inherit;color:inherit;background:none;border:none;padding:0;cursor:pointer}

/* 背景：两团极淡的光 + 一层网格。网格遮罩到顶部，滚下去就散掉 */
.bg{position:fixed;inset:0;z-index:-1;pointer-events:none;
  background:radial-gradient(900px 520px at 18% -12%,rgba(62,224,184,.14),transparent 62%),
             radial-gradient(760px 480px at 88% 4%,rgba(107,155,255,.11),transparent 64%),
             var(--bg)}
.bg::after{content:"";position:absolute;inset:0;
  background-image:linear-gradient(rgba(255,255,255,.03) 1px,transparent 1px),
                   linear-gradient(90deg,rgba(255,255,255,.03) 1px,transparent 1px);
  background-size:68px 68px;
  -webkit-mask-image:radial-gradient(ellipse 70% 55% at 50% 0%,#000 25%,transparent 78%);
  mask-image:radial-gradient(ellipse 70% 55% at 50% 0%,#000 25%,transparent 78%)}

.wrap{max-width:1180px;margin:0 auto;padding:0 28px}

/* 顶栏 */
.top{position:sticky;top:0;z-index:40;border-bottom:1px solid var(--line);
  background:rgba(6,7,10,.72);-webkit-backdrop-filter:blur(16px);backdrop-filter:blur(16px)}
.top-in{display:flex;align-items:center;justify-content:space-between;gap:24px;height:54px}
.brand{display:flex;align-items:center;gap:9px;font:500 11.5px/1 @MONO@;
  letter-spacing:.12em;color:var(--mute);text-transform:uppercase;white-space:nowrap}
.brand b{color:var(--ink);font-weight:600}
.brand i{width:5px;height:5px;border-radius:50%;background:var(--acc);
  box-shadow:0 0 10px var(--acc);display:inline-block}
.nav{display:flex;gap:2px;overflow:auto;scrollbar-width:none}
.nav::-webkit-scrollbar{display:none}
.nav a{font-size:12.5px;color:var(--mute);text-decoration:none;padding:7px 11px;
  border-radius:7px;transition:color .2s,background .2s;white-space:nowrap}
.nav a:hover{color:var(--ink);background:rgba(255,255,255,.055)}

/* 首屏 */
.hero{padding:84px 0 8px}
.eyebrow{display:flex;align-items:center;gap:9px;margin:0 0 22px;
  font:400 11px/1 @MONO@;letter-spacing:.2em;color:var(--acc);text-transform:uppercase}
.led{position:relative;width:6px;height:6px;border-radius:50%;background:var(--acc)}
.led::after{content:"";position:absolute;inset:-5px;border-radius:50%;
  border:1px solid rgba(62,224,184,.6);animation:ping 2.6s ease-out infinite}
@keyframes ping{0%{transform:scale(.6);opacity:.9}70%{transform:scale(2);opacity:0}100%{opacity:0}}
.hero-grid{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:40px;align-items:end}
h1{margin:0;font:600 clamp(40px,6.4vw,76px)/1.02 @SANS@;letter-spacing:-.035em}
.hero-sub{margin:20px 0 0;font:400 16.5px/1.7 @SANS@;color:var(--dim);
  display:flex;flex-wrap:wrap;align-items:center;gap:12px}
.hero-sub .bar{width:26px;height:1px;background:var(--line2)}
.specs{display:grid;gap:0;margin:0;min-width:190px}
.specs div{display:flex;justify-content:space-between;gap:24px;padding:7px 0;
  border-top:1px solid var(--line)}
.specs div:last-child{border-bottom:1px solid var(--line)}
.specs dt{font:400 11px/1.6 @MONO@;letter-spacing:.1em;color:var(--mute);margin:0}
.specs dd{margin:0;font:400 12px/1.6 @MONO@;color:var(--dim);text-align:right}

.hl{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;
  margin:52px 0 0;padding:0;list-style:none;counter-reset:hl}
.hl li{position:relative;padding:24px 22px;border:1px solid var(--line);border-radius:15px;
  background:var(--panel);transition:transform .4s cubic-bezier(.2,.8,.2,1),border-color .4s,box-shadow .4s}
.hl li::before{content:"";position:absolute;top:-1px;left:20px;right:20px;height:1px;
  background:linear-gradient(90deg,transparent,rgba(62,224,184,.55),transparent);opacity:0;transition:opacity .4s}
.hl li:hover{transform:translateY(-3px);border-color:rgba(62,224,184,.28);
  box-shadow:0 22px 44px -30px rgba(62,224,184,.55)}
.hl li:hover::before{opacity:1}
.hl .n{font:600 10.5px/1 @MONO@;letter-spacing:.16em;color:var(--acc)}
.hl p{margin:14px 0 0;font:400 15px/1.85 @SANS@}

/* 区块骨架 */
.sec{margin:104px 0 0;scroll-margin-top:76px}
.sec-hd{display:flex;align-items:baseline;gap:14px;margin-bottom:28px;flex-wrap:wrap}
.sec-hd .no{font:500 11px/1 @MONO@;letter-spacing:.1em;color:var(--acc)}
.sec-hd h2{margin:0;font:600 25px/1.25 @SANS@;letter-spacing:-.015em}
.sec-hd .en{font:400 10.5px/1 @MONO@;letter-spacing:.16em;color:var(--mute);text-transform:uppercase}
.sec-hd .rule{flex:1;min-width:24px;height:1px;background:linear-gradient(90deg,var(--line),transparent)}
.sec-hd .meta{font:400 11px/1 @MONO@;letter-spacing:.06em;color:var(--mute);
  border:1px solid var(--line);border-radius:999px;padding:6px 10px;transition:.25s}
.sec-hd button.meta:hover{color:var(--acc);border-color:rgba(62,224,184,.4)}

.panel{border:1px solid var(--line);border-radius:16px;background:var(--panel);padding:26px}
.dek{margin:0 0 30px;max-width:940px;font:400 18px/1.95 @SANS@;color:var(--body)}
.dek .k{color:var(--ink);box-shadow:inset 0 -1px 0 rgba(62,224,184,.5)}

/* 生命周期 */
.life{display:grid;grid-template-columns:minmax(0,1.32fr) minmax(0,.92fr);gap:14px}
.curve{display:flex;flex-direction:column;justify-content:flex-start;padding:18px 14px 14px}
.curve svg{display:block;width:100%;height:auto;overflow:visible}
.curve-foot{margin:8px 0 0;display:flex;align-items:center;gap:8px;
  font:400 10.5px/1.6 @MONO@;letter-spacing:.04em;color:var(--mute)}
.curve-foot i{width:6px;height:6px;border-radius:50%;background:var(--acc);
  box-shadow:0 0 8px var(--acc)}
.sdefs{list-style:none;margin:auto 0 0;padding:14px 0 0;border-top:1px solid var(--line)}
.sdefs li{display:grid;grid-template-columns:52px 1fr;gap:10px;padding:7px 0;
  font:400 11.5px/1.7 @SANS@;color:var(--mute)}
.sdefs b{font:500 11px/1.7 @MONO@;letter-spacing:.06em;color:var(--mute)}
.sdefs li.on b{color:var(--acc)}
.sdefs li.on span{color:var(--body)}
.cv-band{fill:rgba(255,255,255,.014)}
.cv-band.on{fill:rgba(62,224,184,.055)}
.cv-sep{stroke:rgba(255,255,255,.12);stroke-width:1;stroke-dasharray:2 6}
.cv-grid{stroke:rgba(255,255,255,.05);stroke-width:1}
.cv-axis{stroke:rgba(255,255,255,.14);stroke-width:1}
.cv-area{opacity:0;animation:fadeIn 1.4s 1s forwards}
.cv-line{fill:none;stroke:url(#g1);stroke-width:2.6;stroke-linecap:round;
  stroke-dasharray:1500;stroke-dashoffset:1500;animation:draw 2.6s .15s cubic-bezier(.35,0,.2,1) forwards;
  filter:url(#glow)}
.cv-lb{font:400 10.5px @MONO@;letter-spacing:.1em;fill:var(--mute)}
.cv-lb.on{fill:var(--acc)}
.cv-mk{font:500 9.5px @MONO@;letter-spacing:.16em;fill:var(--acc)}
.cv-ring{fill:none;stroke:var(--acc);stroke-width:1;transform-box:fill-box;transform-origin:center;
  animation:ring 2.8s ease-out infinite}
.cv-dot{fill:var(--acc)}
.cv-stem{stroke:rgba(62,224,184,.45);stroke-width:1;stroke-dasharray:3 5}
@keyframes draw{to{stroke-dashoffset:0}}
@keyframes fadeIn{to{opacity:1}}
@keyframes ring{0%{transform:scale(1);opacity:.6}70%{transform:scale(3);opacity:0}100%{opacity:0}}

.stage-side{display:flex;flex-direction:column;justify-content:center}
.k{font:400 10.5px/1 @MONO@;letter-spacing:.18em;color:var(--mute);text-transform:uppercase}
.stage-name{margin:12px 0 0;font:600 clamp(30px,3.4vw,42px)/1.1 @SANS@;letter-spacing:-.02em}
.stage-name span{display:block;margin-top:8px;font:400 11px/1 @MONO@;letter-spacing:.22em;
  color:var(--acc);text-transform:uppercase}
.stage-reason{margin:18px 0 0;font:400 14.5px/1.85 @SANS@;color:var(--body)}
.signals{list-style:none;margin:22px 0 0;padding:0;border-top:1px solid var(--line)}
.signals li{padding:11px 0;border-bottom:1px solid var(--line)}
.signals .sn{font:500 10.5px/1 @MONO@;letter-spacing:.12em;color:var(--acc2)}
.signals p{margin:6px 0 0;font:400 12.5px/1.72 @SANS@;color:var(--dim)}
.gapnote{margin:16px 0 0;font:400 12.5px/1.8 @SANS@;color:var(--mute);
  border-left:2px solid var(--line2);padding-left:12px}

.actions-hd{margin:34px 0 14px;display:flex;align-items:baseline;gap:12px}
.actions-hd h3{margin:0;font:600 16px/1.4 @SANS@}
.actions-hd span{font:400 11px/1 @MONO@;color:var(--mute);letter-spacing:.08em;
  padding-left:13px;border-left:1px solid var(--line2)}
.actions{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
.act{padding:22px;border:1px solid var(--line);border-radius:14px;background:var(--panel);
  transition:transform .4s cubic-bezier(.2,.8,.2,1),border-color .4s}
.act:hover{transform:translateY(-3px);border-color:rgba(107,155,255,.32)}
.act .ly{display:inline-block;font:500 10px/1 @MONO@;letter-spacing:.1em;color:var(--acc2);
  border:1px solid rgba(107,155,255,.32);border-radius:5px;padding:4px 7px}
.act h4{margin:13px 0 10px;font:600 15.5px/1.6 @SANS@}
.act p{margin:0;font:400 13px/1.8 @SANS@;color:var(--dim)}
.act .why{display:block;margin-top:10px;padding-top:10px;border-top:1px solid var(--line);
  color:var(--mute);font-size:12.5px}

/* 产业链 */
.chain{display:grid;grid-template-columns:1fr 62px 1fr 62px 1fr;align-items:stretch}
.tier{position:relative;padding:24px 20px 22px;border:1px solid var(--line);border-radius:14px;
  background:var(--panel);transition:border-color .4s,transform .4s;overflow:hidden}
.tier::before{content:"";position:absolute;left:20px;right:20px;top:0;height:1px;
  background:linear-gradient(90deg,rgba(62,224,184,.55),rgba(62,224,184,0))}
.tier .idx{position:absolute;right:16px;top:14px;font:500 10px/1 @MONO@;color:var(--mute);letter-spacing:.1em}
.tier:hover{border-color:rgba(62,224,184,.26);transform:translateY(-2px)}
.tier-h{display:flex;align-items:baseline;gap:9px}
.tier-h b{font:600 16px/1.3 @SANS@}
.tier-h i{font:400 9.5px/1 @MONO@;letter-spacing:.16em;color:var(--mute);text-transform:uppercase}
.tier-role{margin:10px 0 0;font:400 12.5px/1.8 @SANS@;color:var(--dim);min-height:44px}
.nodes{display:flex;flex-wrap:wrap;gap:6px;margin-top:16px}
.node{font:400 12.5px/1 @SANS@;padding:8px 11px;border-radius:8px;
  border:1px solid rgba(255,255,255,.1);background:rgba(255,255,255,.028);color:var(--body);
  transition:.3s;cursor:default}
.node:hover{color:var(--acc);border-color:rgba(62,224,184,.45);
  box-shadow:0 0 0 3px rgba(62,224,184,.08);background:rgba(62,224,184,.06)}
.rail{position:relative}
.rail .ln{position:absolute;left:6px;right:6px;top:50%;height:1px;
  background:linear-gradient(90deg,rgba(62,224,184,0),rgba(62,224,184,.7),rgba(62,224,184,0))}
.rail .dt{position:absolute;top:50%;width:5px;height:5px;margin-top:-2.5px;border-radius:50%;
  background:var(--acc);box-shadow:0 0 9px 1px rgba(62,224,184,.85);animation:flow 3.4s linear infinite}
.rail .dt:nth-child(3){animation-delay:1.7s}
@keyframes flow{0%{left:2px;opacity:0}18%{opacity:1}82%{opacity:1}100%{left:calc(100% - 6px);opacity:0}}
.chain-note{margin:14px 0 0;font:400 12px/1.8 @SANS@;color:var(--mute)}

/* 五力 */
.porter{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);gap:14px;align-items:stretch}
.penta{position:relative;aspect-ratio:560/440;padding:0}
.penta svg{position:absolute;inset:0;width:100%;height:100%}
.pf-line{fill:none;stroke:rgba(255,255,255,.13);stroke-width:1}
.pf-in{fill:none;stroke:rgba(255,255,255,.07);stroke-width:1;stroke-dasharray:2 7}
.pf-spoke{stroke:rgba(255,255,255,.06);stroke-width:1;stroke-dasharray:2 6}
.pf-hub{fill:rgba(62,224,184,.05);stroke:rgba(62,224,184,.28);stroke-width:1}
.pf-hub-t{font:500 11px @MONO@;letter-spacing:.14em;fill:var(--acc)}
.pf-hub-s{font:400 9.5px @SANS@;fill:var(--mute)}
.force{position:absolute;transform:translate(-50%,-50%);display:flex;align-items:center;gap:7px;
  padding:9px 13px;border:1px solid var(--line2);border-radius:999px;white-space:nowrap;
  background:rgba(10,13,18,.9);font:400 12.5px/1 @SANS@;color:var(--body);
  -webkit-backdrop-filter:blur(6px);backdrop-filter:blur(6px);
  transition:.3s cubic-bezier(.2,.8,.2,1)}
.force i{font:500 9.5px/1 @MONO@;color:var(--mute);letter-spacing:.06em}
.force:hover{border-color:rgba(62,224,184,.5);color:var(--acc);transform:translate(-50%,-50%) scale(1.04)}
.force.on{border-color:var(--acc);color:var(--acc);
  box-shadow:0 0 0 4px rgba(62,224,184,.1),0 0 24px -4px rgba(62,224,184,.5)}
.force.on i{color:var(--acc)}
.fd-wrap{display:flex;flex-direction:column;justify-content:center;padding:18px 22px}
.fd-hint{margin:0 0 8px;font:400 11.5px/1.7 @SANS@;color:var(--mute)}
.fr{border-bottom:1px solid var(--line)}
.fr:first-of-type{border-top:1px solid var(--line)}
.fr-h{display:grid;grid-template-columns:24px 1fr auto 12px;gap:10px;align-items:center;
  width:100%;text-align:left;padding:14px 2px;transition:color .25s}
.fr-h i{font:500 10px/1 @MONO@;color:var(--mute);font-style:normal}
.fr-h .t{font:500 14px/1.4 @SANS@;transition:color .25s}
.fr-h .q{font:400 11.5px/1 @SANS@;color:var(--mute);white-space:nowrap}
.fr-h .x{font:400 13px/1 @MONO@;color:var(--acc);opacity:.5;transition:transform .3s,opacity .3s}
.fr:hover .t,.fr.on .t{color:var(--acc)}
.fr:hover .x,.fr.on .x{opacity:1}
.fr.on .x{transform:rotate(45deg)}
.fr-b{display:none;padding:0 2px 18px 34px}
.fr.on .fr-b{display:block;animation:rise .4s cubic-bezier(.2,.8,.2,1)}
.fr-b p{margin:0;font:400 13.5px/1.85 @SANS@;color:var(--body)}
.fr-b .fm{margin-top:10px;font:400 10px/1 @MONO@;color:var(--mute);letter-spacing:.06em}
.fd-foot{margin:18px 0 0;padding-top:14px;border-top:1px solid var(--line);
  font:400 11px/1.7 @SANS@;color:var(--mute)}
@keyframes rise{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}

/* 画布 */
.canvas{display:grid;gap:8px;
  grid-template-columns:repeat(5,1fr);
  grid-template-areas:
    "kp ka vp cr cs"
    "kp kr vp ch cs"
    "co co co rv rv"}
.cell{grid-area:auto;display:flex;flex-direction:column;gap:7px;text-align:left;
  padding:16px 15px 34px;min-height:140px;border:1px solid var(--line);border-radius:12px;
  background:rgba(255,255,255,.022);transition:.35s cubic-bezier(.2,.8,.2,1);position:relative}
.cell:hover{background:rgba(255,255,255,.045);border-color:rgba(255,255,255,.2);transform:translateY(-2px)}
.cell .en{font:400 9px/1 @MONO@;letter-spacing:.14em;color:var(--mute);text-transform:uppercase}
.cell .cn{font:600 14.5px/1.4 @SANS@}
.cell .teaser{margin:0;font:400 12px/1.7 @SANS@;color:var(--dim);
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.cell .full{display:none;font:400 12.5px/1.85 @SANS@;color:var(--body)}
.cell .full .ft{display:block}
.cell .full .fm{display:block;margin-top:10px;font:400 10px/1 @MONO@;
  letter-spacing:.06em;color:var(--mute)}
.cell .go{position:absolute;right:12px;bottom:10px;font:400 10px/1 @MONO@;color:var(--acc);
  opacity:.35;transition:.3s}
.cell:hover .go{opacity:1}
.cell.open{border-color:rgba(62,224,184,.4);background:rgba(62,224,184,.045)}
.cell.open .full{display:block;animation:rise .35s}
.cell.open .teaser{display:none}
.cell.open .go{opacity:0}
.canvas .cell:nth-child(1){transition-delay:.02s}
.canvas .cell:nth-child(2){transition-delay:.06s}
.canvas .cell:nth-child(3){transition-delay:.1s}
.canvas .cell:nth-child(4){transition-delay:.14s}
.canvas .cell:nth-child(5){transition-delay:.18s}
.canvas .cell:nth-child(6){transition-delay:.22s}
.canvas .cell:nth-child(7){transition-delay:.26s}
.canvas .cell:nth-child(8){transition-delay:.3s}
.canvas .cell:nth-child(9){transition-delay:.34s}
.cell.gap{border-style:dashed;border-color:rgba(255,255,255,.14)}
.cell.gap .teaser{color:var(--mute)}

/* 公司 */
.company{display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
.co{padding:22px;border:1px solid var(--line);border-radius:14px;background:var(--panel);
  transition:border-color .4s,transform .4s}
.co:hover{border-color:rgba(255,255,255,.2);transform:translateY(-2px)}
.co .ch{display:flex;align-items:baseline;justify-content:space-between;gap:10px}
.co h3{margin:0;font:600 15px/1.4 @SANS@}
.co .sb{margin:9px 0 0;font:400 11.5px/1.6 @SANS@;color:var(--mute)}
.co .bd{margin:12px 0 0;font:400 13px/1.85 @SANS@;color:var(--body)}
.co.gap{border-style:dashed;background:transparent}
.co.gap .bd{color:var(--mute)}
.product{margin-top:12px;padding:24px;border:1px dashed rgba(62,224,184,.3);border-radius:14px;
  background:linear-gradient(180deg,rgba(62,224,184,.045),transparent)}
.product .st{font:500 10px/1 @MONO@;letter-spacing:.12em;color:var(--acc);
  border:1px solid rgba(62,224,184,.35);border-radius:5px;padding:4px 7px}
.product h3{margin:14px 0 0;font:600 17px/1.5 @SANS@}
.product p{margin:10px 0 0;font:400 13px/1.9 @SANS@;color:var(--dim);max-width:820px}
.product .more{margin-top:12px;padding-top:12px;border-top:1px solid rgba(255,255,255,.07);
  color:var(--mute);font-size:12.5px}

/* 建议 */
.adv{list-style:none;margin:0;padding:0;counter-reset:adv}
.adv li{display:grid;grid-template-columns:34px 1fr auto;gap:16px;align-items:start;
  padding:18px 4px;border-top:1px solid var(--line);transition:background .3s}
.adv li:last-child{border-bottom:1px solid var(--line)}
.adv li:hover{background:rgba(255,255,255,.02)}
.adv .i{font:500 11px/2 @MONO@;color:var(--acc)}
.adv .t{font:400 14.5px/1.85 @SANS@}
.adv .ly{font:500 10px/1 @MONO@;letter-spacing:.1em;color:var(--acc2);
  border:1px solid rgba(107,155,255,.28);border-radius:5px;padding:4px 7px;white-space:nowrap}

/* 来源 */
.srcs{margin:104px 0 0;padding-top:26px;border-top:1px solid var(--line);scroll-margin-top:80px}
.src-btn{display:flex;align-items:center;gap:10px;font:400 12px/1 @MONO@;
  letter-spacing:.08em;color:var(--mute);transition:color .25s}
.src-btn:hover{color:var(--ink)}
.src-btn b{font-weight:600;color:var(--acc)}
.src-btn .cv{display:inline-block;transition:transform .3s;font-size:9px}
.src-btn.is-open .cv{transform:rotate(180deg)}
.src-list{display:none;margin-top:20px}
.src-list.is-open{display:block;animation:rise .4s}
.src{display:grid;grid-template-columns:40px 1fr;gap:14px;padding:15px 0;border-bottom:1px solid var(--line)}
.src .i{font:500 10.5px/1.8 @MONO@;color:var(--mute)}
.src .c{margin:0;font:400 13px/1.7 @SANS@;color:var(--body)}
.src .q{margin:6px 0 0;font:400 12px/1.75 @SANS@;color:var(--mute);
  border-left:2px solid var(--line2);padding-left:11px;
  display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.src .m{margin:7px 0 0;font:400 10.5px/1.6 @MONO@;color:var(--mute);word-break:break-all}
.src .m a{color:var(--dim);text-decoration:none;border-bottom:1px solid var(--line2)}
.src .m a:hover{color:var(--acc)}

/* 顶栏右侧的动作：生成 PDF 是显式动作，不自动发生 */
.top-acts{display:flex;align-items:center;gap:8px;margin-left:6px}
.pdf{display:flex;align-items:center;gap:7px;font:400 11.5px/1 @MONO@;letter-spacing:.06em;
  color:var(--dim);border:1px solid var(--line2);border-radius:999px;padding:6px 12px;
  transition:color .25s,border-color .25s,background .25s;white-space:nowrap}
.pdf:hover{color:var(--acc);border-color:rgba(62,224,184,.5);background:rgba(62,224,184,.06)}
.pdf i{width:6px;height:6px;border-radius:1px;border:1px solid currentColor;border-top:none}

/* 集中度：CR4 / CR8 这种能横向比的口径 */
.conc{margin:16px 0 0;padding:13px 15px;border:1px solid var(--line);border-radius:12px;
  background:rgba(62,224,184,.045);display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
.conc .cm{font:600 20px/1 @MONO@;letter-spacing:-.01em;color:var(--acc)}
.conc .cs{font:400 11px/1.5 @SANS@;color:var(--mute)}
.conc.none{background:transparent;border-style:dashed}
.conc.none .cm{font-size:12px;font-weight:400;color:var(--mute);letter-spacing:.06em}

/* 财务 */
.fin{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.06fr);gap:14px;align-items:stretch}
.mts{display:grid;grid-template-columns:repeat(2,1fr);gap:10px}
.mt{padding:18px 18px 15px;border:1px solid var(--line);border-radius:14px;background:var(--panel)}
.mt .lb{font:400 10.5px/1 @MONO@;letter-spacing:.14em;color:var(--mute)}
.mt .vl{margin:11px 0 0;font:600 25px/1.15 @SANS@;letter-spacing:-.02em;white-space:nowrap}
.mt .dt{margin:8px 0 0;font:400 11px/1.3 @MONO@;color:var(--acc);letter-spacing:.02em}
.mt .dt.warn{color:var(--warm)}
/* 收入构成：一条堆叠条 + 明细。颜色只用来把条和行对齐，不代表好坏 */
.segs{margin-top:14px;padding:18px 20px 16px;border:1px solid var(--line);
  border-radius:14px;background:var(--panel)}
.segs-h{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}
.segs-h .st{font:400 10.5px/1 @MONO@;letter-spacing:.14em;color:var(--mute)}
.segs-h .sb{font:400 10.5px/1 @MONO@;letter-spacing:.04em;color:var(--dim)}
.sbar{display:flex;height:10px;margin:14px 0 0;border-radius:999px;overflow:hidden;
  background:rgba(255,255,255,.05)}
.sbar i{display:block;height:100%}
.sg.s1{background:var(--acc)}.sg.s2{background:var(--acc2)}
.sg.s3{background:var(--warm)}.sg.s4{background:#a78bfa}.sg.s5{background:#7dd3fc}
.segs ul{list-style:none;margin:14px 0 0;padding:0}
.segs li{display:grid;grid-template-columns:8px minmax(0,1fr) 100px 62px 88px;
  align-items:center;gap:14px;padding:9px 0;border-bottom:1px solid rgba(255,255,255,.05)}
.segs li:last-child{border-bottom:none;padding-bottom:0}
.segs li .sg{width:8px;height:8px;border-radius:2px}
.segs .nm{font:400 13px/1.5 @SANS@;color:var(--body)}
.segs b{font:500 13px/1 @MONO@;text-align:right;color:var(--ink);white-space:nowrap}
.segs em{font:500 12px/1 @MONO@;font-style:normal;text-align:right;color:var(--acc)}
.segs u{font:400 10.5px/1 @MONO@;text-decoration:none;text-align:right;color:var(--mute)}
.rd{display:flex;align-items:baseline;gap:18px;flex-wrap:wrap;margin-top:12px;
  padding:15px 20px;border:1px solid var(--line);border-radius:14px;background:var(--panel)}
.rd .st{font:400 10.5px/1 @MONO@;letter-spacing:.14em;color:var(--mute)}
.rd b{font:600 21px/1 @SANS@;letter-spacing:-.01em;white-space:nowrap}
.rd .k{font:400 12px/1 @MONO@;color:var(--acc);white-space:nowrap}
.rd em{font:400 10.5px/1.4 @MONO@;font-style:normal;color:var(--mute);margin-left:auto}
.trend{margin-top:12px;padding:18px 20px 14px;border:1px solid var(--line);
  border-radius:14px;background:var(--panel);overflow-x:auto}
.trend table{width:100%;border-collapse:collapse;margin-top:12px;font-variant-numeric:tabular-nums}
.trend th{font:400 10px/1 @MONO@;letter-spacing:.1em;color:var(--mute);text-align:right;
  padding:0 0 9px;white-space:nowrap}
.trend th:first-child,.trend td:first-child{text-align:left}
.trend td{font:400 12.5px/1 @MONO@;color:var(--dim);text-align:right;padding:9px 0;
  border-top:1px solid rgba(255,255,255,.05);white-space:nowrap}
.trend tr.on td{color:var(--ink)}
.trend td.neg{color:var(--warm)}
.trend td.pos{color:var(--acc)}
/* 财务的落点：从数字推到「对我意味着什么」。
   摆成一条链而不是四段并列 —— 这四格有先后：先有数，才有战略，才有岗位，
   最后才轮到我。并排的卡片会读成四个互不相干的观点。 */
.fread{margin-top:14px;padding:20px 22px 18px;border:1px solid var(--line);border-radius:16px;
  background:linear-gradient(180deg,rgba(62,224,184,.05),rgba(255,255,255,.004))}
.fread-h{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}
.fread-h .st{font:400 10.5px/1 @MONO@;letter-spacing:.14em;color:var(--acc)}
.fread-h .sb{font:400 10.5px/1 @MONO@;letter-spacing:.04em;color:var(--mute)}
.fread-c{margin:13px 0 0;font:500 16.5px/1.78 @SANS@;color:var(--ink);letter-spacing:-.005em}
.fchain{display:grid;grid-template-columns:repeat(auto-fit,minmax(196px,1fr));
  gap:26px;margin:20px 0 0}
.fst{position:relative;padding-top:15px;border-top:1px solid var(--line2);
  display:flex;flex-direction:column}
.fst::before{content:"";position:absolute;left:0;top:-1px;width:26px;height:2px;background:var(--acc)}
/* 箭头压在横线上，读成「这条线接到了下一格」，而不是飘在两栏中间 */
.fst:not(:last-child)::after{content:"→";position:absolute;right:-20px;top:-10px;
  font:400 13px/1 @MONO@;color:rgba(255,255,255,.3)}
.fst .k{font:400 9.5px/1 @MONO@;letter-spacing:.14em;color:var(--mute)}
.fst h4{margin:8px 0 0;font:600 13px/1.5 @SANS@;color:var(--ink)}
.fst p{margin:6px 0 0;font:400 12px/1.78 @SANS@;color:var(--dim)}
/* 依据压在格底：正文是判断，依据是这根判断踩在哪。两者分开写，
   读者才能先认同或先反驳，而不是把「推的」当成「查到的」。 */
.fst .bz{margin-top:auto;padding-top:12px;font:400 9.5px/1.65 @MONO@;
  letter-spacing:.02em;color:var(--mute)}
.fst .pyr-tag{margin-top:7px;align-self:flex-start}
/* 最后一格是「我」，换个颜色收尾：前面三格讲公司，这一格讲我能接住什么 */
.fst:last-child{border-top-color:rgba(62,224,184,.45)}
.fst:last-child h4{color:var(--acc)}
.reads{list-style:none;margin:14px 0 0;padding:0;display:grid;
  grid-template-columns:repeat(3,1fr);gap:14px}
.reads li{padding:0 0 0 13px;border-left:1px solid var(--line2);
  font:400 12.5px/1.75 @SANS@;color:var(--body)}
.chart{display:flex;flex-direction:column;justify-content:space-between;padding:18px 16px 12px}
.chart svg{display:block;width:100%;height:auto}
/* 柱子不做入场动画：整块已经靠 .rv 淡入，再给柱子单独设一帧，
   打印和截图时容易停在 opacity:0 上，一页图就只剩几根线。 */
.fb{fill:rgba(107,155,255,.2);stroke:rgba(107,155,255,.45);stroke-width:1}
.fv{font:400 9.5px @MONO@;fill:var(--dim)}
.fmv{font:400 9px @MONO@;fill:var(--acc)}
.fc{font:400 10px @MONO@;letter-spacing:.06em;fill:var(--mute)}
.fl{font:400 9.5px @MONO@;fill:var(--mute);letter-spacing:.02em}
.fd2{fill:var(--acc);stroke:var(--bg);stroke-width:1.5}
.fline{fill:none;stroke:var(--acc);stroke-width:1.8;stroke-linejoin:round;stroke-linecap:round}
.faxis{stroke:rgba(255,255,255,.12);stroke-width:1}
.chart-foot{margin:10px 0 0;font:400 10px/1.6 @MONO@;letter-spacing:.05em;color:var(--mute);
  display:flex;gap:14px;flex-wrap:wrap}
.chart-foot b{font-weight:500;color:var(--dim)}
.chart-foot .k2{color:var(--acc)}
.fn{margin:14px 0 0;font:400 10.5px/1.7 @MONO@;letter-spacing:.03em;color:var(--mute)}

/* 产品判断：生成前在输入页填，报告里直接按金字塔排版，结果页不再可编辑 */
.pjug{margin:16px 0 0;padding:20px 22px;border:1px solid var(--line);border-radius:16px;
  background:var(--panel)}
.pjug-h{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap}
.pjug-h h3{margin:0;font:600 16px/1.4 @SANS@}
.pjug-h .st{font:400 10px/1 @MONO@;letter-spacing:.14em;color:var(--warm);
  border:1px solid rgba(242,196,107,.35);border-radius:999px;padding:5px 8px}
.pjug-h .hint{font:400 11px/1.5 @SANS@;color:var(--mute)}
.pyr-top{padding:16px 18px;border:1px solid rgba(62,224,184,.32);border-radius:12px;
  background:rgba(62,224,184,.06)}
.pyr-k{font:400 10px/1 @MONO@;letter-spacing:.14em;color:var(--acc)}
.pyr-c{margin:9px 0 0;font:500 15px/1.75 @SANS@;color:var(--ink)}
.pyr{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;
  margin-top:28px;position:relative}
.pyr::before{content:"";position:absolute;left:16.667%;right:16.667%;top:-14px;height:1px;background:var(--line2)}
.pyr::after{content:"";position:absolute;left:50%;top:-28px;width:1px;height:14px;background:var(--line2)}
.pyr-n{position:relative;padding:15px 16px 14px;border:1px solid var(--line);border-radius:12px;
  background:rgba(255,255,255,.022)}
.pyr-n::before{content:"";position:absolute;left:50%;top:-14px;width:1px;height:14px;background:var(--line2)}
.pyr-i{font:400 10px/1 @MONO@;letter-spacing:.14em;color:var(--acc)}
.pyr-s{margin:9px 0 0;font:500 13px/1.7 @SANS@;color:var(--ink)}
.pyr-e{margin:7px 0 0;font:400 12px/1.7 @SANS@;color:var(--dim)}
.pyr-tag{display:inline-block;margin-top:10px;padding:4px 7px;border-radius:999px;
  font:400 9.5px/1 @MONO@;letter-spacing:.12em}
.pyr-tag.fact{color:var(--acc2);border:1px solid rgba(107,155,255,.4)}
.pyr-tag.guess{color:var(--warm);border:1px solid rgba(242,196,107,.4)}
.pyr-tag.self{color:var(--dim);border:1px solid var(--line2)}
.pyr-note{margin:16px 0 0;font:400 10.5px/1.7 @MONO@;color:var(--mute)}
@media (max-width:820px){
  .pyr{grid-template-columns:1fr}
  .pyr::before,.pyr::after,.pyr-n::before{display:none}
}
.foot{margin:60px 0 0;padding:26px 0 56px;border-top:1px solid var(--line);
  display:flex;justify-content:space-between;gap:20px;flex-wrap:wrap;
  font:400 11px/1.7 @MONO@;letter-spacing:.04em;color:var(--mute)}

/* 入场。JS 没跑起来时 .rv 直接可见，不能靠动画才显示内容 */
.js .rv{opacity:0;transform:translateY(14px);
  transition:opacity .8s cubic-bezier(.2,.8,.2,1),transform .8s cubic-bezier(.2,.8,.2,1)}
.js .rv.in{opacity:1;transform:none}
@media (prefers-reduced-motion:reduce){
  .js .rv{opacity:1;transform:none;transition:none}
  .cv-line,.cv-ring,.rail .dt,.led::after,.fb{animation:none!important}
  .fb{opacity:1}
  .cv-line{stroke-dashoffset:0}
}

@media (max-width:980px){
  .life,.porter{grid-template-columns:1fr}
  .hl,.actions,.company{grid-template-columns:1fr}
  .fchain{grid-template-columns:1fr;gap:18px}
  .fst:not(:last-child)::after{content:"↓";right:auto;left:2px;top:auto;bottom:-15px}
  .chain{grid-template-columns:1fr;gap:10px}
  .rail{height:34px}
  .rail .ln{left:50%;right:auto;top:0;bottom:0;width:1px;height:auto;
    background:linear-gradient(180deg,rgba(62,224,184,0),rgba(62,224,184,.5),rgba(62,224,184,0))}
  .rail .dt{top:0;left:50%;margin:0 0 0 -2.5px;animation:flowV 3.4s linear infinite}
  @keyframes flowV{0%{top:0;opacity:0}18%{opacity:1}82%{opacity:1}100%{top:100%;opacity:0}}
  /* 窄屏上五边形摆不下，节点列表本身就是导航，图形与按钮一起收起来，
     否则同一份内容会出现两遍。 */
  .penta{display:none}
  .sec-hd .en,.sec-hd .rule{display:none}
  .sec-hd .meta{margin-left:auto}
  .canvas{grid-template-columns:1fr 1fr;grid-template-areas:none}
  .cell{min-height:0}
  .hero-grid{grid-template-columns:1fr;gap:26px}
  .specs{min-width:0}
}

@page{size:A4;margin:14mm 12mm}
@media print{
  :root{--bg:#fff;--ink:#12161c;--body:#1b2027;--dim:#414a58;--mute:#6c7684;
    --line:#dcdde0;--line2:#b9bcc2;--acc:#0a7a63;--acc2:#2b5fd9;--warm:#8a6a12;
    --panel:#fff}
  body{background:#fff;color:var(--ink);font-size:10pt}
  .bg,.top,.foot{display:none}
  .wrap{max-width:none;padding:0}
  .hero{padding:0 0 8px}
  h1{font-size:26pt}
  .hl{margin-top:16px;gap:6px;grid-template-columns:repeat(3,1fr)}
  .hl li{padding:14px 14px}
  .hl p{font-size:9.5pt;line-height:1.7}
  .hl li,.panel,.act,.tier,.co,.cell,.product{background:#fff!important;border-color:#dcdde0!important;
    box-shadow:none!important;transform:none!important}
  .sec{margin-top:24px;break-inside:auto}
  .sec-hd{break-after:avoid}
  .actions-hd{break-after:avoid}
  .js .rv{opacity:1!important;transform:none!important;transition:none!important}
  .cv-line{stroke-dashoffset:0!important;animation:none!important;filter:none}
  .cv-ring,.rail .dt,.led::after{display:none}
  /* A4 是单栏，但能并排的都并排，否则一页只放得下一两块，剩下的全是空白 */
  .chain{grid-template-columns:1fr 26px 1fr 26px 1fr}
  .rail{height:auto}
  .rail .ln{left:3px;right:3px;top:50%;bottom:auto;width:auto;height:1px;background:#dcdde0}
  .curve svg{height:auto}
  .curve{padding:12px 10px 10px}
  .hero-sub{margin-top:10px;font-size:10pt}
  .specs div{padding:4px 0}
  .hl{margin-top:12px}
  .dek{margin-bottom:20px;font-size:11pt;line-height:1.85}
  .porter{grid-template-columns:1fr 1fr}
  .penta{display:block;aspect-ratio:auto;height:300px}
  /* 深色描边在纸上等于隐形，打印时整套图形换成浅底深线 */
  .pf-line{stroke:#b9bec6}
  .pf-in{stroke:#dcdde0}
  .pf-spoke{stroke:#e4e5e8}
  .pf-hub{fill:rgba(10,122,99,.06);stroke:rgba(10,122,99,.4)}
  .force{background:#fff;border-color:#b9bec6;color:#1b2027;box-shadow:none}
  .cv-band{fill:rgba(0,0,0,.012)}
  .cv-band.on{fill:rgba(10,122,99,.07)}
  .cv-grid{stroke:rgba(0,0,0,.06)}
  .cv-axis{stroke:#c9ccd2}
  .actions,.company{grid-template-columns:repeat(3,1fr)}
  .canvas{grid-template-columns:repeat(5,1fr);
    grid-template-areas:"kp ka vp cr cs" "kp kr vp ch cs" "co co co rv rv"}
  .cell{min-height:0;padding:10px 10px 16px}
  .cell .full{font-size:8.5pt;line-height:1.65}
  .fb{fill:rgba(43,95,217,.14);stroke:#2b5fd9}
  .faxis{stroke:#dcdde0}
  .fl,.fv{fill:#414a58}
  .fd2{fill:var(--acc);stroke:#fff}
  /* 构成条与研发条：纸上是白底，深色面板和亮色色块都得换掉 */
  .segs,.rd{background:#fff!important;border-color:#dcdde0!important}
  .segs li{border-color:#e8e9ec}
  .sbar{background:#e8e9ec}
  .segs .nm,.rd b{color:#1b2027}
  .segs u,.rd em{color:#6c7684}
  .sg.s4{background:#7c5cd6}.sg.s5{background:#1f7fa8}
  /* 产品判断默认不展示：打印时只有填过内容的才出现，编辑控件一律不印 */
  .pjug{background:#fff!important;border-color:#dcdde0!important}
  .pjug .fn{color:#6c7684}
  /* 四格链在 A4 上是两行两列，箭头会指错方向，一律收掉 */
  .fread{background:#fff!important;border-color:#dcdde0!important}
  .fchain{grid-template-columns:repeat(2,1fr);gap:14px 20px}
  .fst:not(:last-child)::after{display:none}
  .fst h4{color:#1b2027}
  .fst:last-child h4{color:var(--acc)}
  .fst p{color:#1b2027}
  /* 依据行在纸上要能看清：屏上 9.5px 的灰字印出来会糊成一条 */
  .fst .bz{font-size:8.4pt;line-height:1.5;color:#4b5563}
  .fread-c{font-size:11pt}
  .pyr-top{background:#fff!important;border-color:#0a7a63}
  .pyr-n{background:#fff!important;border-color:#dcdde0!important}
  .pyr::before,.pyr::after,.pyr-n::before{background:#c9ccd2}
  .pyr-e{color:#1b2027}
  .pyr-note{color:#6c7684}
  .cell .full,.fr-b,.src-list{display:block!important}
  .cell .teaser,.cell .go,.fd-hint,.fr-h .x{display:none!important}
  .src-list{margin-top:10px}
  .src,.adv li,.co,.tier,.act{break-inside:avoid}
  .cv-area{opacity:1!important;animation:none!important}
  a{text-decoration:none}
}
""".replace("@SANS@", FONT_SANS).replace("@MONO@", FONT_MONO)

JS = """
document.documentElement.classList.add('js');
(function(){
  var reveal = document.querySelectorAll('.rv');
  if('IntersectionObserver' in window){
    var io = new IntersectionObserver(function(es){
      es.forEach(function(e){ if(e.isIntersecting){ e.target.classList.add('in'); io.unobserve(e.target); } });
    }, {threshold:.06, rootMargin:'0px 0px -8% 0px'});
    reveal.forEach(function(el){ io.observe(el); });
  } else {
    reveal.forEach(function(el){ el.classList.add('in'); });
  }
  // 兜底：万一观察器没被触发（打印预览、无头截图、某些嵌入环境），
  // 首屏内容也必须出来。宁可少一段入场动画，不可是一片空白。
  setTimeout(function(){
    reveal.forEach(function(el){
      if(el.classList.contains('in')) return;
      var r = el.getBoundingClientRect();
      if(r.top < window.innerHeight * 1.25) el.classList.add('in');
    });
  }, 500);

  var btn = document.getElementById('src-toggle'), list = document.getElementById('src-list');
  function openSrc(){
    if(!list || list.classList.contains('is-open')) return;
    list.classList.add('is-open'); if(btn){ btn.classList.add('is-open'); btn.setAttribute('aria-expanded','true'); }
  }
  if(btn && list){
    btn.addEventListener('click', function(){
      var on = list.classList.toggle('is-open');
      btn.classList.toggle('is-open', on);
      btn.setAttribute('aria-expanded', on ? 'true' : 'false');
    });
  }
  document.querySelectorAll('[data-open-src]').forEach(function(el){
    el.addEventListener('click', function(){
      openSrc();
      var sec = document.getElementById('srcs');
      if(sec) sec.scrollIntoView({behavior:'smooth', block:'start'});
    });
  });

  var cells = [].slice.call(document.querySelectorAll('.cell'));
  cells.forEach(function(cell){
    cell.addEventListener('click', function(){
      var wasOpen = cell.classList.contains('open');
      cells.forEach(function(c){ c.classList.remove('open'); });
      if(!wasOpen) cell.classList.add('open');
    });
  });

  var nodes = [].slice.call(document.querySelectorAll('.force'));
  var rows = [].slice.call(document.querySelectorAll('.fr'));
  function pick(i){
    nodes.forEach(function(n){ n.classList.toggle('on', n.getAttribute('data-force') === i); });
    rows.forEach(function(r){
      var on = r.getAttribute('data-force') === i;
      r.classList.toggle('on', on);
      var h = r.querySelector('.fr-h');
      if(h) h.setAttribute('aria-expanded', on ? 'true' : 'false');
    });
  }
  nodes.forEach(function(n){
    n.addEventListener('click', function(){
      var i = n.getAttribute('data-force');
      var row = rows.filter(function(r){ return r.getAttribute('data-force') === i; })[0];
      var open = !!row && row.classList.contains('on');
      pick(open ? '' : i);
    });
  });
  rows.forEach(function(r){
    var head = r.querySelector('.fr-h');
    if(!head) return;
    head.addEventListener('click', function(){
      pick(r.classList.contains('on') ? '' : r.getAttribute('data-force'));
    });
  });

  // 生成 PDF 是显式动作：点一下才走浏览器打印，不点就不会有文件。
  var pdf = document.getElementById('pdf-btn');
  if(pdf) pdf.addEventListener('click', function(){
    if(document.activeElement && document.activeElement.blur) document.activeElement.blur();
    window.print();
  });
})();
"""

# ── 生命周期曲线 ────────────────────────────────────────────────
# 手工定的锚点。曲线只用来看形状，不用来读数值，所以坐标写死比拟合更可控。
CURVE_POINTS: tuple[tuple[float, float], ...] = (
    (20.0, 296.0),
    (120.0, 290.0),
    (255.0, 150.0),
    (420.0, 44.0),
    (560.0, 26.0),
    (604.0, 38.0),
    (634.0, 62.0),
)
STAGE_POINT = {"导入期": 1, "成长期": 2, "成熟期": 3, "衰退期": 5}

# 四段的定义写在页面上：读者要判断「它凭什么说是成长期」，就得先知道四段的分界。
# 这是理论定义，不是对这家公司的断言，所以不需要来源。
STAGE_DEF: tuple[tuple[str, str], ...] = (
    ("导入期", "技术路线未定，用户少，都在烧钱验证需求"),
    ("成长期", "需求放量，玩家涌入，价格下探，标准未固化"),
    ("成熟期", "增速放缓，渗透率接近上限，份额向头部集中"),
    ("衰退期", "需求总量下降，被替代品挤出"),
)
BANDS: tuple[tuple[str, float, float], ...] = (
    ("导入期", 20.0, 180.0),
    ("成长期", 180.0, 330.0),
    ("成熟期", 330.0, 500.0),
    ("衰退期", 500.0, 650.0),
)
BASELINE = 300.0


def _curve_path(points: tuple[tuple[float, float], ...]) -> str:
    """Catmull-Rom 转三次贝塞尔。

    好处是曲线一定穿过锚点 —— 标记点直接放在锚点上就不会飘到线外。
    """
    pts = [points[0], *points, points[-1]]
    out = [f"M{pts[1][0]:.1f},{pts[1][1]:.1f}"]
    for i in range(1, len(pts) - 2):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[i + 1], pts[i + 2]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        out.append(f"C{c1[0]:.1f},{c1[1]:.1f} {c2[0]:.1f},{c2[1]:.1f} {p2[0]:.1f},{p2[1]:.1f}")
    return " ".join(out)


def _curve_svg(stage: str | None) -> str:
    path = _curve_path(CURVE_POINTS)
    area = f"{path} L{CURVE_POINTS[-1][0]:.1f},{BASELINE} L{CURVE_POINTS[0][0]:.1f},{BASELINE} Z"

    parts: list[str] = [
        '<svg viewBox="0 0 664 344" role="img" aria-label="行业生命周期曲线">',
        "<defs>",
        '<linearGradient id="g1" x1="0" y1="0" x2="1" y2="0">',
        '<stop offset="0" stop-color="#3ee0b8" stop-opacity=".45"/>',
        '<stop offset=".45" stop-color="#3ee0b8"/>',
        '<stop offset="1" stop-color="#6b9bff"/>',
        "</linearGradient>",
        '<linearGradient id="g2" x1="0" y1="0" x2="0" y2="1">',
        '<stop offset="0" stop-color="#3ee0b8" stop-opacity=".15"/>',
        '<stop offset=".65" stop-color="#3ee0b8" stop-opacity=".045"/>',
        '<stop offset="1" stop-color="#3ee0b8" stop-opacity="0"/>',
        "</linearGradient>",
        '<filter id="glow" x="-30%" y="-30%" width="160%" height="160%">',
        '<feGaussianBlur stdDeviation="4" result="b"/>',
        '<feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>',
        "</filter>",
        "</defs>",
    ]

    for name, x0, x1 in BANDS:
        on = " on" if name == stage else ""
        parts.append(
            f'<rect class="cv-band{on}" x="{x0}" y="20" width="{x1 - x0}" height="{BASELINE - 20}" rx="6"/>'
        )
    for y in (80.0, 140.0, 200.0, 260.0):
        parts.append(f'<line class="cv-grid" x1="20" y1="{y}" x2="634" y2="{y}"/>')
    for _, _, x1 in BANDS[:-1]:
        parts.append(f'<line class="cv-sep" x1="{x1}" y1="24" x2="{x1}" y2="{BASELINE}"/>')
    parts.append(f'<line class="cv-axis" x1="20" y1="{BASELINE}" x2="634" y2="{BASELINE}"/>')
    parts.append(f'<path class="cv-area" d="{area}" fill="url(#g2)"/>')
    parts.append(f'<path class="cv-line" d="{path}"/>')

    for name, x0, x1 in BANDS:
        on = " on" if name == stage else ""
        parts.append(
            f'<text class="cv-lb{on}" x="{(x0 + x1) / 2:.0f}" y="324" text-anchor="middle">{name}</text>'
        )

    if stage in STAGE_POINT:
        mx, my = CURVE_POINTS[STAGE_POINT[stage]]
        parts.append(f'<line class="cv-stem" x1="{mx}" y1="{my + 12}" x2="{mx}" y2="{BASELINE}"/>')
        parts.append(f'<circle class="cv-ring" cx="{mx}" cy="{my}" r="9"/>')
        parts.append(f'<circle class="cv-dot" cx="{mx}" cy="{my}" r="4.6"/>')
        parts.append(f'<text class="cv-mk" x="{mx}" y="{my - 22}" text-anchor="middle">当前</text>')

    parts.append("</svg>")
    return "".join(parts)


# ── 组件 ──────────────────────────────────────────────────────
def _head(no: str, title: str, en: str, count: int) -> str:
    # 没有材料就不挂标签 —— 一个写着「无外部材料」的胶囊只是占位，不提供信息。
    meta = f'<button class="meta" data-open-src>{count} 条材料</button>' if count else ""
    return (
        f'<div class="sec-hd"><span class="no">{no}</span>'
        f'<h2>{escape(title)}</h2><span class="en">{escape(en)}</span>'
        f'<span class="rule"></span>{meta}</div>'
    )


def _status_tag(section: Section) -> str:
    tag = STATUS_TAG.get(section.status, "")
    return f'<span class="st">{escape(tag)}</span>' if tag else ""


def _conc(stage: StageView) -> str:
    """集中度只认 CRn。

    没有就明写「未披露」并指出该补什么 —— 让招聘者看到我们知道
    「份额向头部集中」不是一个可比的指标。
    """
    if stage.concentration is None:
        return (
            '<p class="conc none"><span class="cm">CR4 / CR8 未披露</span>'
            '<span class="cs">材料只给了定性描述，补券商研报或招股书才有口径</span></p>'
        )
    c = stage.concentration
    scope = f'<span class="cs">{escape(c.scope)}</span>' if c.scope else ""
    return (
        f'<p class="conc"><span class="cm">{escape(c.label)}</span>'
        f'<span class="cs">{escape(_cr_gloss(c.label))}</span>{scope}</p>'
    )


CR_NUM = {"3": "三", "4": "四", "5": "五", "8": "八", "10": "十"}


def _cr_gloss(label: str) -> str:
    """CR4 → 前四家合计份额。缩写不解释就是黑话。"""
    match = re.match(r"CR\s?(\d+)", label)
    n = CR_NUM.get(match.group(1)) if match else None
    return f"前{n}家合计份额" if n else "集中度"


def _stage_block(report: Report, count: int) -> str:
    stage: StageView | None = report.stage
    dek = escape(report.trend.body) if report.trend and report.trend.status == "有结论" else ""

    if stage is None or not stage.judged:
        reason = (stage.note if stage else "") or "材料不足以判定所处阶段。"
        side = (
            '<div class="panel stage-side rv">'
            '<p class="k">当前阶段</p>'
            '<h3 class="stage-name">未判定</h3>'
            f'<p class="stage-reason">{escape(reason)}</p></div>'
        )
    else:
        signals = "".join(
            f'<li><span class="sn">{escape(s.name)}</span><p>{escape(s.text)}</p></li>'
            for s in stage.signals
        )
        note = f'<p class="gapnote">{escape(stage.note)}</p>' if stage.note else ""
        side = (
            '<div class="panel stage-side rv">'
            '<p class="k">当前阶段 / 判定依据</p>'
            f'<h3 class="stage-name">{escape(stage.stage)}'
            f"<span>{STAGE_EN.get(stage.stage, '')}</span></h3>"
            + (f'<p class="stage-reason">{escape(stage.reason)}</p>' if stage.reason else "")
            + _conc(stage)
            + (f'<ul class="signals">{signals}</ul>' if signals else "")
            + note
            + "</div>"
        )

    actions = ""
    if stage is not None and stage.actions:
        cards = "".join(
            '<div class="act rv">'
            + (f'<span class="ly">{escape(a.layer)}</span>' if a.layer else "")
            + f"<h4>{escape(a.action)}</h4>"
            f"<p>{escape(a.why)}</p></div>"
            for a in stage.actions
        )
        actions = (
            '<div class="actions-hd"><h3>研发应对</h3>'
            "<span>这个阶段该把研发资源往哪挪</span></div>"
            f'<div class="actions">{cards}</div>'
        )

    dek_html = f'<p class="dek rv">{dek}</p>' if dek else ""
    return (
        _head("01", "行业趋势与生命周期", "Life Cycle", count)
        + dek_html
        + '<div class="life"><div class="panel curve rv">'
        + _curve_svg(stage.stage if stage else "")
        + '<span class="curve-foot"><i></i>曲线只表示阶段形状，不表示数值刻度</span>'
        + _stage_defs(stage.stage if stage else "")
        + f"</div>{side}</div>"
        + actions
    )


def _stage_defs(current: str) -> str:
    rows = "".join(
        f'<li class="{"on" if name == current else ""}">'
        f"<b>{escape(name)}</b><span>{escape(desc)}</span></li>"
        for name, desc in STAGE_DEF
    )
    return f'<ul class="sdefs">{rows}</ul>'


def _tier(no: int, name: str, tier: TierView) -> str:
    nodes = "".join(f'<span class="node">{escape(n)}</span>' for n in tier.nodes)
    en = {"上游": "Upstream", "中游": "Midstream", "下游": "Downstream"}.get(name, "")
    return (
        f'<div class="tier rv"><span class="idx">{no:02d}</span>'
        f'<div class="tier-h"><b>{escape(name)}</b><i>{en}</i></div>'
        + (f'<p class="tier-role">{escape(tier.role)}</p>' if tier.role else "")
        + f'<div class="nodes">{nodes}</div></div>'
    )


def _chain_block(report: Report, count: int) -> str:
    html = _head("02", "产业链上下游", "Value Chain", count)
    if report.chain:
        rail = '<div class="rail" aria-hidden="true"><span class="ln"></span><span class="dt"></span><span class="dt"></span></div>'
        html += (
            '<div class="chain">'
            + _tier(1, "上游", report.chain[0])
            + rail
            + _tier(2, "中游", report.chain[1])
            + rail
            + _tier(3, "下游", report.chain[2])
            + "</div>"
        )
        if report.chain_section and report.chain_section.body:
            html += f'<p class="chain-note rv">{escape(report.chain_section.body)}</p>'
        return html

    # 拆不出三段就不画断链，直接给文字 —— 半张图比没有图更误导。
    body = report.chain_section
    if body is None:
        return html + '<p class="fd-hint">行业层没有上下游结论。</p>'
    text = body.body if body.status == "有结论" else (body.note or "本节暂无公开信息。")
    return html + f'<div class="panel rv"><p class="fd-body">{escape(text)}</p></div>'


def _porter_block(report: Report, count: int) -> str:
    sections = report.porter
    if not sections:
        return (
            _head("03", "竞争格局", "Five Forces", count) + '<p class="fd-hint">没有五力结论。</p>'
        )

    # 五边形顶点，按 560×440 的视野换算成百分比。按钮用百分比定位，
    # 容器又是同一个比例，所以缩放时节点始终落在顶点上。
    spots = ("50%,7.9%", "81.4%,37%", "69.4%,84%", "30.6%,84%", "18.6%,37%")
    buttons: list[str] = []
    rows: list[str] = []
    for i, section in enumerate(sections):
        label = section.title
        left, top = spots[i].split(",")
        buttons.append(
            f'<button class="force" style="left:{left};top:{top}" '
            f'data-force="{i}" type="button"><i>{i + 1:02d}</i>{escape(label)}</button>'
        )
        if section.status == "有结论":
            body = f"<p>{escape(section.body)}</p>"
        else:
            body = f'<p style="color:var(--mute)">{escape(section.note or "暂无公开信息。")}</p>'
        rows.append(
            f'<div class="fr" data-force="{i}">'
            f'<button class="fr-h" type="button" aria-expanded="false">'
            f'<i>{i + 1:02d}</i><span class="t">{escape(label)}</span>'
            f'<span class="q">{escape(section.subtitle)}</span><span class="x">＋</span></button>'
            f'<div class="fr-b">{body}'
            f'<p class="fm">依据 {section.fact_count} 条材料</p></div></div>'
        )

    diagram = (
        '<svg viewBox="0 0 560 440" aria-hidden="true">'
        '<polygon class="pf-line" points="280,35 456,162.8 388.7,369.7 171.3,369.7 104,162.8"/>'
        '<polygon class="pf-in" points="280,100 394.1,182.9 350.5,317.1 209.5,317.1 165.9,182.9"/>'
        '<line class="pf-spoke" x1="280" y1="220" x2="280" y2="35"/>'
        '<line class="pf-spoke" x1="280" y1="220" x2="456" y2="162.8"/>'
        '<line class="pf-spoke" x1="280" y1="220" x2="388.7" y2="369.7"/>'
        '<line class="pf-spoke" x1="280" y1="220" x2="171.3" y2="369.7"/>'
        '<line class="pf-spoke" x1="280" y1="220" x2="104" y2="162.8"/>'
        '<circle class="pf-hub" cx="280" cy="220" r="58"/>'
        '<text class="pf-hub-t" x="280" y="216" text-anchor="middle">五力</text>'
        '<text class="pf-hub-s" x="280" y="236" text-anchor="middle">点节点看详细</text>'
        "</svg>"
    )

    return (
        _head("03", "竞争格局 · 波特五力", "Five Forces", count)
        + '<div class="porter"><div class="panel penta rv">'
        + diagram
        + "".join(buttons)
        + '</div><div class="panel fd-wrap rv">'
        + '<p class="fd-hint">点下面任一条展开结论与材料数；桌面端也可以直接点五边形节点。</p>'
        + "".join(rows)
        + '<p class="fd-foot">五力不给分数：分数是编出来的，结论才是要看的。</p>'
        + "</div></div>"
    )


def _canvas_block(report: Report, count: int) -> str:
    if not report.canvas:
        return (
            _head("04", "商业模式画布", "Business Model Canvas", count)
            + '<p class="fd-hint">没有画布结论。</p>'
        )

    cells: list[str] = []
    for section in report.canvas:
        area = CANVAS_AREA.get(section.title, "")
        gap = section.status != "有结论"
        cls = "cell rv" + (" gap" if gap else "")
        if gap:
            teaser = escape(section.note or "暂无公开信息。")
            full = teaser
        else:
            teaser = escape(section.body)
            full = f'<span class="ft">{escape(section.body)}</span>'
        cells.append(
            f'<button class="{cls}" style="grid-area:{area}" type="button">'
            f'<span class="en">{escape(CANVAS_EN.get(section.title, ""))}</span>'
            f'<span class="cn">{escape(section.title)}</span>'
            f'<span class="teaser">{teaser}</span>'
            f'<span class="full">{full}'
            + (
                f'<span class="fm">依据 {section.fact_count} 条材料</span>'
                if section.fact_count
                else ""
            )
            + "</span>"
            f'<span class="go">{"缺口" if gap else "展开 ＋"}</span></button>'
        )

    return (
        _head("04", "商业模式画布", "Business Model Canvas", count)
        + f'<div class="canvas">{"".join(cells)}</div>'
        + '<p class="chain-note rv">按经典九宫排布：左边是「怎么造」，中间是「卖什么」，'
        "右边是「卖给谁」，底下两格是钱进钱出。点任一格展开原文结论。</p>"
    )


def _product_block(report: Report) -> str:
    """产品判断：在输入页填，报告里按金字塔排版。

    结果页不给编辑入口 —— 报告一旦生成就该是定稿，能边看边改的东西不叫报告。
    形状固定成「一句结论 + 三条支撑 + 每条标事实 / 推断」：招聘官看的是结构，
    不是文采；自由文本框填出来八成是一段散文，金字塔读不出来。
    """
    product = report.product
    if product is None or not product.claim:
        return ""

    support_cards = "".join(
        f'<div class="pyr-n"><span class="pyr-i">支撑 {index + 1}</span>'
        f'<p class="pyr-s">{escape(item.claim)}</p>'
        + (f'<p class="pyr-e">{escape(item.evidence)}</p>' if item.evidence else "")
        + f'<span class="pyr-tag {"guess" if item.kind == "推断" else "fact"}">'
        f"{escape(item.kind)}</span></div>"
        for index, item in enumerate(product.supports)
    )
    note = "本节为作者判断，不来自检索。"
    if product.is_sample:
        note += "标 * 的数字为示意值，未做一手测算。"

    return (
        '<div class="pjug rv">'
        '<div class="pjug-h"><span class="st">可选</span>'
        "<h3>产品优缺点</h3>"
        '<span class="hint">生成前填写，随报告一起定稿</span></div>'
        '<div class="pyr-top"><span class="pyr-k">结论</span>'
        f'<p class="pyr-c">{escape(product.claim)}</p></div>'
        f'<div class="pyr">{support_cards}</div>'
        f'<p class="pyr-note">{note}</p>'
        "</div>"
    )


def _company_block(report: Report, count: int) -> str:
    cards: list[str] = []
    for section in report.company_sections:
        gap = section.status != "有结论"
        body = section.body if not gap else (section.note or "暂无公开信息。")
        cards.append(
            f'<div class="co rv{" gap" if gap else ""}">'
            f'<div class="ch"><h3>{escape(section.title)}</h3>{_status_tag(section)}</div>'
            f'<p class="sb">{escape(section.subtitle)}</p>'
            f'<p class="bd">{escape(body)}</p></div>'
        )
    return (
        _head("05", "公司位置", "Company", count)
        + f'<div class="company">{"".join(cards)}</div>'
        + _product_block(report)
    )


LAYER_RE = re.compile(r"^[（(](战略层|范围层|结构层|框架层|表现层)[）)]\s*")


def _finance_block(report: Report, count: int) -> str:
    """财务分析。只放结论：指标、趋势图、读数，最后落到「对我意味着什么」。

    明细（收入构成、研发、五年表）搬到页尾那一节 —— 正文要能一口气读完，
    想复算的人自己往下翻，不必先越过三张表才看到判断。
    """
    fin = report.finance
    if fin is None or not fin.metrics:
        return ""

    cards = "".join(
        f'<div class="mt"><span class="lb">{escape(m.label)}</span>'
        f'<p class="vl">{escape(m.value)}</p>'
        + (f'<p class="dt{" warn" if m.note else ""}">{escape(m.delta)}</p>' if m.delta else "")
        + "</div>"
        for m in fin.metrics
    )

    chart = _finance_chart(fin)
    reads = "".join(f"<li>{escape(r)}</li>" for r in fin.readings) if fin.readings else ""
    note = (
        f'<p class="fn">数据来自东方财富 F10 接口 · {escape(fin.market)} · 合并口径 · '
        "季度披露，非实时</p>"
    )
    return (
        _head("06", "财务分析", "Financials", count)
        + '<div class="fin"><div class="panel rv">'
        + f'<div class="mts">{cards}</div></div>'
        + f'<div class="panel chart rv">{chart}</div></div>'
        + (f'<ul class="reads rv">{reads}</ul>' if reads else "")
        + _read_block(fin)
        + note
    )


def _read_block(fin: FinanceView) -> str:
    """从数字推到「对我意味着什么」。

    第一格是算出来的（研发、capex、营收同区间对比），后面三格是作者判断 ——
    战略、岗位、我能不能接住，这三件事接口里没有，检索也查不到。
    所以每格都挂一个成色标签：事实能核，推断能驳，主张能被追问。
    """
    read = fin.read
    if read is None or not read.claim:
        return ""

    steps: list[str] = []
    if fin.shift:
        steps.append(
            '<div class="fst"><span class="k">01 数字</span>'
            "<h4>钱挪到哪了</h4>"
            f"<p>{escape(fin.shift)}</p>"
            '<span class="bz">依据 东财 F10 年报：研发、资本开支、营收取同一区间</span>'
            '<span class="pyr-tag fact">事实</span></div>'
        )
    for index, card in enumerate(read.cards, start=len(steps) + 1):
        tone = "self" if card.kind == "作者判断" else ("fact" if card.kind == "事实" else "guess")
        steps.append(
            f'<div class="fst"><span class="k">{index:02d} {escape(card.label)}</span>'
            f"<h4>{escape(card.title)}</h4>"
            f"<p>{escape(card.text)}</p>"
            + (f'<span class="bz">依据 {escape(card.basis)}</span>' if card.basis else "")
            + f'<span class="pyr-tag {tone}">{escape(card.kind)}</span></div>'
        )
    if not steps:
        return ""

    note = f'<p class="fn">{escape(read.note)}</p>' if read.note else ""
    return (
        '<div class="fread rv"><div class="fread-h">'
        '<span class="st">这笔钱意味着什么</span>'
        '<span class="sb">一条链：数 → 公司 → 团队 → 我；每格底下印着它踩在哪</span></div>'
        f'<p class="fread-c">{escape(read.claim)}</p>'
        f'<div class="fchain">{"".join(steps)}</div>{note}</div>'
    )


def _breakdown_block(report: Report) -> str:
    """页尾的明细：收入构成、研发投入、五年趋势。

    放在页尾不是因为不重要，是因为它是「可以自己复算的那一层」：
    读正文的人不需要它，想追问的人一定需要它。
    """
    fin = report.finance
    if fin is None:
        return ""
    body = _segment_panel(fin) + _rd_strip(fin) + _trend_table(fin)
    if not body:
        return ""
    return (
        _head("08", "财务拆解", "Breakdown", 0)
        + body
        + '<p class="fn">口径：合并报表；年度数只取年报，季度数按各市场披露原样标注。'
        "分部级收入与研发资本化比例写在年报附注，本 demo 未取。</p>"
    )


def _segment_panel(fin: FinanceView) -> str:
    """收入构成：一条堆叠条 + 一份明细。

    用堆叠条而不是饼图：饼图比长度难读，五块以上就分不清 9% 和 11%。
    条上的每一段都对应下面一行，颜色只是对齐用的。
    """
    if not fin.segments:
        return ""
    bar = "".join(
        f'<i class="sg s{index + 1}" style="width:{seg.ratio:.2f}%"></i>'
        for index, seg in enumerate(fin.segments)
    )
    rows = "".join(
        f'<li><i class="sg s{index + 1}"></i>'
        f'<span class="nm">{escape(seg.name)}</span>'
        f'<b>{escape(seg.revenue)}</b>'
        f"<em>{escape(seg.share)}</em>"
        f'<u>{escape(seg.gross_margin)}</u>'
        "</li>"
        for index, seg in enumerate(fin.segments)
    )
    note = f'<p class="fn">{escape(fin.segment_note)}</p>' if fin.segment_note else ""
    return (
        '<div class="segs rv"><div class="segs-h"><span class="st">收入构成</span>'
        f'<span class="sb">{escape(fin.segment_basis)}</span></div>'
        f'<div class="sbar">{bar}</div>'
        f"<ul>{rows}</ul>{note}</div>"
    )


def _rd_strip(fin: FinanceView) -> str:
    """研发投入一行。期次必须跟着走：这数不是每期都有，混进当期会读错。"""
    rd = fin.rd
    if rd is None:
        return ""
    head, _, detail = rd.basis.partition("（")
    detail = detail.rstrip("）")
    people = f'<span class="k">{escape(rd.people)}</span>' if rd.people else ""
    ratio = f'<span class="k">{escape(rd.people_ratio)}</span>' if rd.people_ratio else ""
    tail = f"{escape(rd.label)} · {escape(detail)}" if detail else escape(rd.label)
    return (
        '<div class="rd rv">'
        f'<span class="st">{escape(head)}</span>'
        f"<b>{escape(rd.amount)}</b>"
        f'<span class="k">{escape(rd.share)}</span>'
        f"{people}{ratio}"
        f"<em>{tail}</em></div>"
    )


def _trend_table(fin: FinanceView) -> str:
    """历年趋势。季度口径三家不一样（A 股给累计、美股给单季），
    所以这张表只放年报 —— 只有年报是横着能比的刻度。
    """
    rows = fin.trend
    if not rows:
        return ""

    def cell(value: str, cls: str = "") -> str:
        # 负号在最前面，所以看首字符就知道该不该上暖色
        if value.startswith("-"):
            cls = "neg"
        return f'<td class="{cls}">{escape(value)}</td>' if cls else f"<td>{escape(value)}</td>"

    pieces: list[str] = []
    for index, row in enumerate(rows):
        flag = ' class="on"' if index == len(rows) - 1 else ""
        pieces.append(
            f"<tr{flag}>"
            f"<td>{escape(row.year)}</td>"
            f"{cell(row.revenue)}"
            f"{cell(row.rd)}"
            f"{cell(row.rd_yoy)}"
            f"{cell(row.capex)}"
            f"{cell(row.ocf)}"
            f"{cell(row.fcf)}"
            "</tr>"
        )
    body = "".join(pieces)
    return (
        '<div class="trend rv"><div class="segs-h"><span class="st">历年趋势</span>'
        f'<span class="sb">{escape(fin.trend_note)}</span></div>'
        "<table><thead><tr><th>年度</th><th>营收</th><th>研发费用</th><th>同比</th>"
        "<th>资本开支</th><th>经营现金流</th><th>自由现金流</th></tr></thead>"
        f"<tbody>{body}</tbody></table>"
        '<p class="fn">自由现金流 = 经营现金流 − 资本开支，由本表自行计算；'
        "资本开支取绝对值（接口三个市场正负号不一致）。</p></div>"
    )


def _finance_chart(fin: FinanceView) -> str:
    """营收柱 + 毛利率折线，上下两条独立坐标带。

    不做双轴叠一张图：营收以百亿计、毛利率以十个百分点计，叠在一起时
    数值标签会正好压在折线上，读起来像两组数字在打架。分开画，各自有各自的基线。
    """
    periods = fin.periods
    if len(periods) < 2:
        return '<p class="fd-hint">只有一期财务数据，画不出趋势。</p>'

    width = 620.0
    left, right = 8.0, 8.0
    plot_w = width - left - right
    slot = plot_w / len(periods)

    bar_top, bar_base = 26.0, 172.0
    line_top, line_base = 200.0, 250.0
    height = 286.0

    revenues = [p.revenue or 0.0 for p in periods]
    peak = max(revenues) or 1.0
    margins = [p.gross_margin for p in periods]
    known = [m for m in margins if m is not None]
    m_high = max(known) if known else 0.0
    m_low = min(known) if known else 0.0
    m_span = (m_high - m_low) or 1.0

    bars: list[str] = []
    labels: list[str] = []
    dots: list[str] = []
    joints: list[str] = []
    for i, (period, revenue, margin) in enumerate(zip(periods, revenues, margins, strict=True)):
        cx = left + slot * (i + 0.5)
        bar_w = min(slot * 0.46, 48.0)
        ratio = revenue / peak if revenue else 0.0
        bar_h = max(3.0, (bar_base - bar_top) * ratio) if revenue else 0.0
        y = bar_base - bar_h
        bars.append(
            f'<rect class="fb" x="{cx - bar_w / 2:.1f}" y="{y:.1f}" '
            f'width="{bar_w:.1f}" height="{bar_h:.1f}" rx="3"/>'
        )
        if revenue:
            bars.append(
                f'<text class="fv" x="{cx:.1f}" y="{y - 8:.1f}" text-anchor="middle">'
                f"{revenue / 1e8:,.0f}</text>"
            )
        if margin is not None:
            my = line_base - (line_base - line_top) * ((margin - m_low) / m_span)
            dots.append(f'<circle class="fd2" cx="{cx:.1f}" cy="{my:.1f}" r="3"/>')
            dots.append(
                f'<text class="fmv" x="{cx:.1f}" y="{my - 9:.1f}" text-anchor="middle">'
                f"{margin:.1f}</text>"
            )
            joints.append(f"{cx:.1f},{my:.1f}")
        labels.append(
            f'<text class="fl" x="{cx:.1f}" y="{height - 8:.1f}" text-anchor="middle">'
            f"{escape(period.label)}</text>"
        )

    line = f'<polyline class="fline" points="{" ".join(joints)}"/>' if len(joints) > 1 else ""
    return (
        f'<svg viewBox="0 0 {width:.0f} {height:.0f}" role="img" aria-label="营收与毛利率趋势">'
        '<text class="fc" x="8" y="12">营收（亿元）</text>'
        f'<line class="faxis" x1="{left}" y1="{bar_base}" x2="{width - right}" y2="{bar_base}"/>'
        + "".join(bars)
        + '<text class="fc" x="8" y="190">毛利率（%）</text>'
        f'<line class="faxis" x1="{left}" y1="{line_base}" x2="{width - right}" y2="{line_base}"/>'
        + line
        + "".join(dots)
        + "".join(labels)
        + "</svg>"
        + '<p class="chart-foot"><span>柱 <b>营收</b> · 线 <b>毛利率</b>，各自独立坐标</span>'
        f"<span>最近 {len(periods)} 期</span></p>"
    )


def _advice_block(report: Report) -> str:
    section = report.suggestions
    if section is None or not section.items:
        return ""
    rows: list[str] = []
    for i, item in enumerate(section.items, start=1):
        match = LAYER_RE.match(item)
        layer = match.group(1) if match else ""
        text = item[match.end() :] if match else item
        tag = f'<span class="ly">{layer}</span>' if layer else "<span></span>"
        rows.append(
            f'<li><span class="i">{i:02d}</span><span class="t">{escape(text)}</span>{tag}</li>'
        )
    return (
        _head("07", "优化建议", "Recommendations", 0) + f'<ol class="adv rv">{"".join(rows)}</ol>'
    )


def _sources(report: Report) -> str:
    facts = report.facts()
    if not facts:
        return ""
    today = _today(report.generated_at)
    rows: list[str] = []
    for i, fact in enumerate(facts, start=1):
        stale = fact.year is not None and today.year - fact.year >= STALE_AFTER_YEARS
        meta = " · ".join(
            x
            for x in (
                _clip(fact.source_title, 46) if fact.source_title else "",
                f"{fact.year} 年" if fact.year else "",
                escape(fact.metric) if fact.metric else "",
                "数据超两年，仅作参考" if stale else "",
            )
            if x
        )
        rows.append(
            f'<div class="src"><span class="i">{i:02d}</span><div>'
            f'<p class="c">{escape(fact.claim)}</p>'
            f'<p class="q">{escape(fact.quote)}</p>'
            f'<p class="m"><a href="{escape(fact.url)}" target="_blank" rel="noopener">'
            f"{escape(_short_url(fact.url))}</a> · {meta}</p></div></div>"
        )
    return (
        '<section class="srcs" id="srcs">'
        f'<button class="src-btn" id="src-toggle" aria-expanded="false">'
        f'来源与核对 · 共 <b>{len(facts)}</b> 条公开材料 <span class="cv">▼</span></button>'
        '<p class="chain-note">正文结论全部由这些材料支撑。每条都带原句 —— '
        "点开可以逐条核对，也能看出哪句是我们概括的。</p>"
        f'<div class="src-list" id="src-list">{"".join(rows)}</div></section>'
    )


def _short_url(url: str) -> str:
    rest = url.split("://", 1)[-1]
    host, _, path = rest.partition("/")
    if not path:
        return host
    tail = path[:30] + "…" if len(path) > 30 else path
    return f"{host}/{tail}"


def _clip(text: str, limit: int = 40) -> str:
    return text if len(text) <= limit else text[:limit] + "…"


def _today(generated_at: str) -> date:
    try:
        return date.fromisoformat(generated_at[:10])
    except ValueError:
        return date.today()


def _stamp(generated_at: str) -> str:
    """页面上显示到分钟。只写日期的话，改完再打开会分不清看到的是新版还是缓存。"""
    day = generated_at[:10]
    minute = generated_at[11:16]
    return f"{day} {minute}" if len(minute) == 5 and minute[2] == ":" else day


def render_report(report: Report) -> str:
    facts = report.facts()
    total = len(facts)

    nav_items: list[tuple[str, str]] = []
    if report.stage is not None or report.trend is not None:
        nav_items.append(("life", "生命周期"))
    if report.chain or report.chain_section is not None:
        nav_items.append(("chain", "产业链"))
    if report.porter:
        nav_items.append(("porter", "五力"))
    if report.canvas:
        nav_items.append(("canvas", "画布"))
    if report.company_sections:
        nav_items.append(("company", "公司"))
    if report.finance is not None:
        nav_items.append(("finance", "财务"))
    if report.suggestions is not None:
        nav_items.append(("advice", "建议"))
    if report.finance is not None and (
        report.finance.segments or report.finance.rd is not None or report.finance.trend
    ):
        nav_items.append(("breakdown", "拆解"))

    nav = "".join(f'<a href="#{key}">{escape(label)}</a>' for key, label in nav_items)

    highlights = ""
    if report.highlights:
        items = "".join(
            f'<li><span class="n">{i:02d}</span><p>{escape(h)}</p></li>'
            for i, h in enumerate(report.highlights, start=1)
        )
        highlights = f'<ol class="hl rv">{items}</ol>'

    stage_count = 0
    if report.stage is not None:
        stage_count = len(report.stage.signals) + (1 if report.trend else 0)

    sections = [
        _stage_block(report, stage_count),
        _chain_block(report, len(report.chain_section.facts) if report.chain_section else 0),
        _porter_block(report, sum(s.fact_count for s in report.porter)),
        _canvas_block(report, sum(s.fact_count for s in report.canvas)),
        _company_block(report, sum(s.fact_count for s in report.company_sections)),
        # 财务放在建议之前：建议要落在钱上，先给数字再给动作，读起来才顺。
        _finance_block(report, 1 if report.finance and report.finance.source else 0),
        _advice_block(report),
        # 明细压到最后：正文给判断，页尾给能自己复算的那一层。
        _breakdown_block(report),
    ]
    body = "".join(
        f'<section class="sec" id="{key}">{block}</section>'
        for key, block in zip(
            ("life", "chain", "porter", "canvas", "company", "finance", "advice", "breakdown"),
            sections,
            strict=True,
        )
        if block
    )

    specs = (
        f"<div><dt>行业</dt><dd>{escape(report.industry)}</dd></div>"
        f"<div><dt>材料</dt><dd>{total} 条</dd></div>"
        f"<div><dt>版本</dt><dd>{escape(report.version)}</dd></div>"
        f"<div><dt>生成</dt><dd>{escape(_stamp(report.generated_at))}</dd></div>"
    )

    return (
        "<!doctype html>\n"
        '<html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{escape(report.company)} · 公司与行业理解</title>"
        f"<style>{CSS}</style></head><body>"
        '<div class="bg" aria-hidden="true"></div>'
        '<header class="top"><div class="wrap top-in">'
        f'<div class="brand"><i></i>公司与行业理解 <b>／ {escape(report.company)}</b></div>'
        f'<nav class="nav">{nav}<a href="#srcs">来源</a></nav>'
        '<div class="top-acts"><button class="pdf" id="pdf-btn" type="button">'
        "<i></i>生成 PDF 文件</button></div>"
        "</div></header>"
        '<main class="wrap">'
        '<section class="hero">'
        '<p class="eyebrow rv"><span class="led"></span>公司 &amp; 行业理解 / 定制版</p>'
        '<div class="hero-grid"><div>'
        f"<h1>{escape(report.company)}</h1>"
        f'<p class="hero-sub"><span>{escape(report.industry)}</span>'
        f'<span class="bar"></span><span>{escape(report.role)}</span></p>'
        "</div>"
        f'<dl class="specs">{specs}</dl></div>'
        f"{highlights}"
        "</section>"
        f"{body}"
        f"{_sources(report)}"
        '<footer class="foot"><span>行业与公司结论来自公开材料，'
        "财务数据来自东方财富 F10 接口，产品实测未做</span>"
        f"<span>{escape(_stamp(report.generated_at))} 生成 · {total} 条来源</span></footer>"
        f"</main><script>{JS}</script></body></html>"
    )
