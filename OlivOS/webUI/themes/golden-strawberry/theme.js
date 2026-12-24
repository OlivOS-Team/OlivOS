'use strict';

// 金草莓 (Golden Strawberry) — Goldberries × Hard Clears 社区榜单主题行为模块。
// 内嵌 1:1 原版像素草莓多帧精灵（铂金草莓 / 金草莓 / 银草莓，按官方 Sprites.xml 循环）、
// 多景深飘雪星尘层、羽毛呼吸环、页面切入交错动效与主按钮金星粒子；unmount() 完整清理。
(window.OlivOSThemeBehaviors = window.OlivOSThemeBehaviors || {})['golden-strawberry'] = (() => {
  const SVG_NS = 'http://www.w3.org/2000/svg';
  const SPRITES = {"golden":{"w":18,"h":16,"ms":80,"loop":[0,1,2,3,4,5,0,1,2,3,4,5,0,1,2,3,4,5,0,1,2,3,4,5,0,1,2,3,4,5,6,7],"palette":["#000000","#7299ba","#755716","#8a760f","#bc1616","#dec02a","#ffee42","#ffffff"],"frames":[["M3,0h2v1h-2zM8,0h2v1h-2zM13,0h2v1h-2zM3,1h1v1h-1zM5,1h1v1h-1zM7,1h1v1h-1zM10,1h1v1h-1zM12,1h1v1h-1zM14,1h1v1h-1zM3,2h1v1h-1zM6,2h1v1h-1zM11,2h1v1h-1zM14,2h1v1h-1zM3,3h1v1h-1zM14,3h1v1h-1zM3,4h1v1h-1zM14,4h1v1h-1zM4,5h10v1h-10zM5,6h1v1h-1zM12,6h1v1h-1zM4,7h1v1h-1zM13,7h1v1h-1zM4,8h1v1h-1zM13,8h1v1h-1zM4,9h1v1h-1zM13,9h1v1h-1zM4,10h1v1h-1zM13,10h1v1h-1zM5,11h1v1h-1zM12,11h1v1h-1zM6,12h1v1h-1zM11,12h1v1h-1zM7,13h1v1h-1zM10,13h1v1h-1zM8,14h2v1h-2z","","M4,3h1v1h-1zM13,3h1v1h-1zM4,4h1v1h-1zM13,4h1v1h-1zM6,6h6v1h-6z","M4,1h1v1h-1zM13,1h1v1h-1zM4,2h1v1h-1zM13,2h1v1h-1zM5,4h1v1h-1zM8,4h2v1h-2zM12,4h1v1h-1zM5,7h1v1h-1zM11,7h2v1h-2zM5,9h1v1h-1zM8,9h1v1h-1zM12,9h1v1h-1zM6,10h1v1h-1zM10,10h2v1h-2zM7,11h4v1h-4zM8,12h2v1h-2z","M7,2h4v1h-4zM7,3h4v1h-4z","M8,1h2v1h-2zM5,2h1v1h-1zM12,2h1v1h-1zM5,3h2v1h-2zM11,3h2v1h-2zM6,4h2v1h-2zM10,4h2v1h-2zM6,7h4v1h-4zM6,8h2v1h-2zM9,8h3v1h-3zM6,9h2v1h-2zM9,9h1v1h-1zM11,9h1v1h-1zM5,10h1v1h-1zM7,10h3v1h-3zM12,10h1v1h-1zM6,11h1v1h-1zM11,11h1v1h-1zM7,12h1v1h-1zM10,12h1v1h-1zM8,13h2v1h-2z","M10,7h1v1h-1zM5,8h1v1h-1zM8,8h1v1h-1zM12,8h1v1h-1zM10,9h1v1h-1z",""],["M5,0h2v1h-2zM10,0h3v1h-3zM4,1h1v1h-1zM7,1h1v1h-1zM9,1h1v1h-1zM12,1h2v1h-2zM3,2h1v1h-1zM8,2h1v1h-1zM13,2h1v1h-1zM3,3h1v1h-1zM14,3h1v1h-1zM3,4h1v1h-1zM14,4h1v1h-1zM4,5h10v1h-10zM5,6h1v1h-1zM12,6h1v1h-1zM4,7h1v1h-1zM13,7h1v1h-1zM4,8h1v1h-1zM13,8h1v1h-1zM4,9h1v1h-1zM13,9h1v1h-1zM4,10h1v1h-1zM13,10h1v1h-1zM5,11h1v1h-1zM12,11h1v1h-1zM6,12h1v1h-1zM11,12h1v1h-1zM7,13h1v1h-1zM10,13h1v1h-1zM8,14h2v1h-2z","","M5,4h2v1h-2zM6,6h6v1h-6z","M5,3h2v1h-2zM4,4h1v1h-1zM7,4h1v1h-1zM10,4h2v1h-2zM5,7h1v1h-1zM12,7h1v1h-1zM6,9h1v1h-1zM9,9h1v1h-1zM6,10h1v1h-1zM11,10h1v1h-1zM7,11h4v1h-4zM8,12h2v1h-2z","M10,2h2v1h-2zM9,3h3v1h-3z","M5,1h2v1h-2zM10,1h2v1h-2zM4,2h4v1h-4zM9,2h1v1h-1zM12,2h1v1h-1zM4,3h1v1h-1zM7,3h2v1h-2zM12,3h2v1h-2zM8,4h2v1h-2zM12,4h2v1h-2zM6,7h6v1h-6zM5,8h1v1h-1zM7,8h2v1h-2zM10,8h3v1h-3zM5,9h1v1h-1zM7,9h2v1h-2zM10,9h1v1h-1zM12,9h1v1h-1zM5,10h1v1h-1zM7,10h4v1h-4zM12,10h1v1h-1zM6,11h1v1h-1zM11,11h1v1h-1zM7,12h1v1h-1zM10,12h1v1h-1zM8,13h2v1h-2z","M6,8h1v1h-1zM9,8h1v1h-1zM11,9h1v1h-1z",""],["M7,0h2v1h-2zM10,0h4v1h-4zM4,1h1v1h-1zM6,1h1v1h-1zM9,1h1v1h-1zM11,1h1v1h-1zM14,1h1v1h-1zM3,2h1v1h-1zM5,2h1v1h-1zM10,2h1v1h-1zM14,2h1v1h-1zM3,3h1v1h-1zM14,3h1v1h-1zM3,4h1v1h-1zM14,4h1v1h-1zM4,5h10v1h-10zM5,6h1v1h-1zM12,6h1v1h-1zM4,7h1v1h-1zM13,7h1v1h-1zM4,8h1v1h-1zM13,8h1v1h-1zM4,9h1v1h-1zM13,9h1v1h-1zM4,10h1v1h-1zM13,10h1v1h-1zM5,11h1v1h-1zM12,11h1v1h-1zM6,12h1v1h-1zM11,12h1v1h-1zM7,13h1v1h-1zM10,13h1v1h-1zM8,14h2v1h-2z","","M10,1h1v1h-1zM7,4h2v1h-2zM6,6h6v1h-6z","M7,3h2v1h-2zM6,4h1v1h-1zM9,4h1v1h-1zM12,4h2v1h-2zM5,7h1v1h-1zM7,9h1v1h-1zM10,9h1v1h-1zM6,10h1v1h-1zM12,10h1v1h-1zM7,11h4v1h-4zM8,12h2v1h-2z","M12,2h2v1h-2zM12,3h2v1h-2z","M7,1h2v1h-2zM12,1h2v1h-2zM4,2h1v1h-1zM6,2h4v1h-4zM11,2h1v1h-1zM4,3h3v1h-3zM9,3h3v1h-3zM4,4h2v1h-2zM10,4h2v1h-2zM6,7h7v1h-7zM5,8h2v1h-2zM8,8h2v1h-2zM11,8h2v1h-2zM6,9h1v1h-1zM8,9h2v1h-2zM11,9h1v1h-1zM5,10h1v1h-1zM7,10h5v1h-5zM6,11h1v1h-1zM11,11h1v1h-1zM7,12h1v1h-1zM10,12h1v1h-1zM8,13h2v1h-2z","M7,8h1v1h-1zM10,8h1v1h-1zM5,9h1v1h-1zM12,9h1v1h-1z",""],["M4,0h1v1h-1zM8,0h2v1h-2zM13,0h1v1h-1zM3,1h1v1h-1zM5,1h1v1h-1zM7,1h1v1h-1zM10,1h1v1h-1zM12,1h1v1h-1zM14,1h1v1h-1zM3,2h1v1h-1zM6,2h1v1h-1zM11,2h1v1h-1zM14,2h1v1h-1zM3,3h1v1h-1zM14,3h1v1h-1zM3,4h1v1h-1zM14,4h1v1h-1zM4,5h10v1h-10zM5,6h1v1h-1zM12,6h1v1h-1zM4,7h1v1h-1zM13,7h1v1h-1zM4,8h1v1h-1zM13,8h1v1h-1zM4,9h1v1h-1zM13,9h1v1h-1zM4,10h1v1h-1zM13,10h1v1h-1zM5,11h1v1h-1zM12,11h1v1h-1zM6,12h1v1h-1zM11,12h1v1h-1zM7,13h1v1h-1zM10,13h1v1h-1zM8,14h2v1h-2z","","M8,4h2v1h-2zM6,6h6v1h-6z","M8,3h2v1h-2zM4,4h1v1h-1zM7,4h1v1h-1zM10,4h1v1h-1zM13,4h1v1h-1zM5,7h1v1h-1zM12,7h1v1h-1zM8,9h1v1h-1zM11,9h1v1h-1zM6,10h1v1h-1zM11,10h1v1h-1zM7,11h4v1h-4zM8,12h2v1h-2z","M4,2h1v1h-1zM13,2h1v1h-1zM4,3h1v1h-1zM13,3h1v1h-1z","M4,1h1v1h-1zM8,1h2v1h-2zM13,1h1v1h-1zM5,2h1v1h-1zM7,2h4v1h-4zM12,2h1v1h-1zM5,3h3v1h-3zM10,3h3v1h-3zM5,4h2v1h-2zM11,4h2v1h-2zM7,7h5v1h-5zM5,8h3v1h-3zM9,8h2v1h-2zM12,8h1v1h-1zM5,9h1v1h-1zM7,9h1v1h-1zM9,9h2v1h-2zM12,9h1v1h-1zM5,10h1v1h-1zM7,10h4v1h-4zM12,10h1v1h-1zM6,11h1v1h-1zM11,11h1v1h-1zM7,12h1v1h-1zM10,12h1v1h-1zM8,13h2v1h-2z","M6,7h1v1h-1zM8,8h1v1h-1zM11,8h1v1h-1zM6,9h1v1h-1z",""],["M4,0h4v1h-4zM9,0h2v1h-2zM3,1h1v1h-1zM6,1h1v1h-1zM8,1h1v1h-1zM11,1h1v1h-1zM13,1h1v1h-1zM3,2h1v1h-1zM7,2h1v1h-1zM12,2h1v1h-1zM14,2h1v1h-1zM3,3h1v1h-1zM14,3h1v1h-1zM3,4h1v1h-1zM14,4h1v1h-1zM4,5h10v1h-10zM5,6h1v1h-1zM12,6h1v1h-1zM4,7h1v1h-1zM13,7h1v1h-1zM4,8h1v1h-1zM13,8h1v1h-1zM4,9h1v1h-1zM13,9h1v1h-1zM4,10h1v1h-1zM13,10h1v1h-1zM5,11h1v1h-1zM12,11h1v1h-1zM6,12h1v1h-1zM11,12h1v1h-1zM7,13h1v1h-1zM10,13h1v1h-1zM8,14h2v1h-2z","","M7,1h1v1h-1zM9,4h2v1h-2zM6,6h6v1h-6z","M9,3h2v1h-2zM4,4h2v1h-2zM8,4h1v1h-1zM11,4h1v1h-1zM5,7h1v1h-1zM11,7h2v1h-2zM6,9h1v1h-1zM10,9h1v1h-1zM6,10h1v1h-1zM8,10h1v1h-1zM10,10h3v1h-3zM7,11h4v1h-4zM8,12h2v1h-2z","M4,2h2v1h-2zM4,3h2v1h-2z","M4,1h2v1h-2zM9,1h2v1h-2zM6,2h1v1h-1zM8,2h4v1h-4zM13,2h1v1h-1zM6,3h3v1h-3zM11,3h3v1h-3zM6,4h2v1h-2zM12,4h2v1h-2zM7,7h4v1h-4zM5,8h1v1h-1zM7,8h3v1h-3zM11,8h2v1h-2zM5,9h1v1h-1zM7,9h1v1h-1zM9,9h1v1h-1zM11,9h2v1h-2zM5,10h1v1h-1zM7,10h1v1h-1zM9,10h1v1h-1zM6,11h1v1h-1zM11,11h1v1h-1zM7,12h1v1h-1zM10,12h1v1h-1zM8,13h2v1h-2z","M6,7h1v1h-1zM6,8h1v1h-1zM10,8h1v1h-1zM8,9h1v1h-1z",""],["M4,0h4v1h-4zM11,0h2v1h-2zM3,1h1v1h-1zM5,1h1v1h-1zM8,1h1v1h-1zM10,1h1v1h-1zM13,1h1v1h-1zM3,2h2v1h-2zM9,2h1v1h-1zM14,2h1v1h-1zM3,3h1v1h-1zM14,3h1v1h-1zM3,4h1v1h-1zM14,4h1v1h-1zM4,5h10v1h-10zM5,6h1v1h-1zM12,6h1v1h-1zM4,7h1v1h-1zM13,7h1v1h-1zM4,8h1v1h-1zM13,8h1v1h-1zM4,9h1v1h-1zM13,9h1v1h-1zM4,10h1v1h-1zM13,10h1v1h-1zM5,11h1v1h-1zM12,11h1v1h-1zM6,12h1v1h-1zM11,12h1v1h-1zM7,13h1v1h-1zM10,13h1v1h-1zM8,14h2v1h-2z","","M4,1h1v1h-1zM11,4h2v1h-2zM6,6h6v1h-6z","M11,3h2v1h-2zM4,4h1v1h-1zM6,4h2v1h-2zM10,4h1v1h-1zM5,7h1v1h-1zM10,7h3v1h-3zM7,9h1v1h-1zM11,9h1v1h-1zM6,10h1v1h-1zM9,10h1v1h-1zM11,10h1v1h-1zM7,11h4v1h-4zM8,12h2v1h-2z","M6,2h2v1h-2zM6,3h2v1h-2z","M6,1h2v1h-2zM11,1h2v1h-2zM5,2h1v1h-1zM8,2h1v1h-1zM10,2h4v1h-4zM4,3h2v1h-2zM8,3h3v1h-3zM13,3h1v1h-1zM5,4h1v1h-1zM8,4h2v1h-2zM13,4h1v1h-1zM7,7h3v1h-3zM5,8h2v1h-2zM8,8h3v1h-3zM12,8h1v1h-1zM5,9h2v1h-2zM8,9h1v1h-1zM10,9h1v1h-1zM12,9h1v1h-1zM5,10h1v1h-1zM7,10h2v1h-2zM10,10h1v1h-1zM12,10h1v1h-1zM6,11h1v1h-1zM11,11h1v1h-1zM7,12h1v1h-1zM10,12h1v1h-1zM8,13h2v1h-2z","M6,7h1v1h-1zM7,8h1v1h-1zM11,8h1v1h-1zM9,9h1v1h-1z",""],["M3,0h2v1h-2zM8,0h2v1h-2zM13,0h2v1h-2zM3,1h1v1h-1zM5,1h1v1h-1zM7,1h1v1h-1zM10,1h1v1h-1zM12,1h1v1h-1zM14,1h1v1h-1zM3,2h1v1h-1zM6,2h1v1h-1zM11,2h1v1h-1zM14,2h1v1h-1zM3,3h1v1h-1zM14,3h1v1h-1zM3,4h1v1h-1zM14,4h1v1h-1zM4,5h10v1h-10zM5,6h1v1h-1zM12,6h1v1h-1zM4,7h1v1h-1zM13,7h1v1h-1zM4,8h1v1h-1zM13,8h1v1h-1zM4,9h1v1h-1zM13,9h1v1h-1zM4,10h1v1h-1zM13,10h1v1h-1zM5,11h1v1h-1zM12,11h1v1h-1zM6,12h1v1h-1zM11,12h1v1h-1zM7,13h1v1h-1zM10,13h1v1h-1zM8,14h2v1h-2z","M4,1h1v1h-1zM13,1h1v1h-1zM8,2h2v1h-2zM8,3h2v1h-2zM6,6h1v1h-1zM8,6h2v1h-2zM11,6h1v1h-1zM5,7h1v1h-1zM12,7h1v1h-1zM5,8h1v1h-1zM12,8h1v1h-1zM5,9h1v1h-1zM12,9h1v1h-1zM5,10h1v1h-1zM12,10h1v1h-1zM6,11h1v1h-1zM11,11h1v1h-1zM7,12h1v1h-1zM10,12h1v1h-1zM8,13h2v1h-2z","","","","","","M8,1h2v1h-2zM4,2h2v1h-2zM7,2h1v1h-1zM10,2h1v1h-1zM12,2h2v1h-2zM4,3h4v1h-4zM10,3h4v1h-4zM4,4h10v1h-10zM7,6h1v1h-1zM10,6h1v1h-1zM6,7h6v1h-6zM6,8h6v1h-6zM6,9h6v1h-6zM6,10h6v1h-6zM7,11h4v1h-4zM8,12h2v1h-2z"],["M3,1h2v1h-2zM8,1h3v1h-3zM13,1h2v1h-2zM3,2h1v1h-1zM5,2h3v1h-3zM10,2h3v1h-3zM14,2h1v1h-1zM3,3h1v1h-1zM6,3h1v1h-1zM11,3h1v1h-1zM14,3h1v1h-1zM3,4h1v1h-1zM14,4h1v1h-1zM3,5h1v1h-1zM14,5h1v1h-1zM4,6h10v1h-10zM4,7h1v1h-1zM13,7h1v1h-1zM4,8h1v1h-1zM13,8h1v1h-1zM4,9h1v1h-1zM13,9h1v1h-1zM4,10h1v1h-1zM13,10h1v1h-1zM4,11h1v1h-1zM13,11h1v1h-1zM5,12h1v1h-1zM12,12h1v1h-1zM6,13h1v1h-1zM11,13h1v1h-1zM7,14h1v1h-1zM10,14h1v1h-1zM8,15h2v1h-2z","M4,2h1v1h-1zM13,2h1v1h-1zM4,3h1v1h-1zM8,3h2v1h-2zM13,3h1v1h-1zM4,4h1v1h-1zM8,4h2v1h-2zM13,4h1v1h-1zM4,5h2v1h-2zM8,5h2v1h-2zM12,5h2v1h-2zM5,7h8v1h-8zM5,8h3v1h-3zM10,8h3v1h-3zM5,9h2v1h-2zM11,9h2v1h-2zM5,10h2v1h-2zM11,10h2v1h-2zM5,11h3v1h-3zM10,11h3v1h-3zM6,12h6v1h-6zM7,13h4v1h-4zM8,14h2v1h-2z","","","","","","M8,2h2v1h-2zM5,3h1v1h-1zM7,3h1v1h-1zM10,3h1v1h-1zM12,3h1v1h-1zM5,4h3v1h-3zM10,4h3v1h-3zM6,5h2v1h-2zM10,5h2v1h-2zM8,8h2v1h-2zM7,9h4v1h-4zM7,10h4v1h-4zM8,11h2v1h-2z"]]},"silver":{"w":18,"h":16,"ms":80,"loop":[0,1,2,3,4,5,0,1,2,3,4,5,0,1,2,3,4,5,0,1,2,3,4,5,0,1,2,3,4,5,6,7],"palette":["#000000","#004eba","#096dff","#657ed4","#6a8497","#7299ba","#a2c1da","#babbc0","#e7e9ef","#f5f5f5","#ffffff"],"frames":[["M5,0h1v1h-1zM8,0h2v1h-2zM12,0h1v1h-1zM4,1h1v1h-1zM6,1h2v1h-2zM10,1h2v1h-2zM13,1h1v1h-1zM4,2h1v1h-1zM13,2h1v1h-1zM4,3h1v1h-1zM13,3h1v1h-1zM4,4h10v1h-10zM5,5h1v1h-1zM12,5h1v1h-1zM4,6h1v1h-1zM13,6h1v1h-1zM4,7h1v1h-1zM13,7h1v1h-1zM4,8h1v1h-1zM13,8h1v1h-1zM4,9h1v1h-1zM13,9h1v1h-1zM5,10h1v1h-1zM12,10h1v1h-1zM6,11h1v1h-1zM11,11h1v1h-1zM7,12h1v1h-1zM10,12h1v1h-1zM8,13h2v1h-2z","","M8,2h2v1h-2zM8,3h2v1h-2z","M6,5h1v1h-1zM8,5h2v1h-2zM11,5h1v1h-1z","M7,5h1v1h-1zM10,5h1v1h-1zM5,6h1v1h-1zM11,6h2v1h-2zM5,8h1v1h-1zM8,8h1v1h-1zM12,8h1v1h-1zM6,9h1v1h-1zM10,9h2v1h-2zM7,10h4v1h-4zM8,11h2v1h-2z","","M5,1h1v1h-1zM12,1h1v1h-1zM5,2h2v1h-2zM11,2h2v1h-2zM5,3h2v1h-2zM11,3h2v1h-2z","M6,6h4v1h-4zM6,7h2v1h-2zM9,7h3v1h-3zM6,8h2v1h-2zM9,8h1v1h-1zM11,8h1v1h-1zM5,9h1v1h-1zM7,9h3v1h-3zM12,9h1v1h-1zM6,10h1v1h-1zM11,10h1v1h-1zM7,11h1v1h-1zM10,11h1v1h-1zM8,12h2v1h-2z","M8,1h2v1h-2zM7,3h1v1h-1zM10,3h1v1h-1z","M7,2h1v1h-1zM10,2h1v1h-1zM10,6h1v1h-1zM5,7h1v1h-1zM8,7h1v1h-1zM12,7h1v1h-1zM10,8h1v1h-1z",""],["M5,0h2v1h-2zM9,0h2v1h-2zM12,0h1v1h-1zM4,1h1v1h-1zM7,1h2v1h-2zM11,1h3v1h-3zM4,2h1v1h-1zM13,2h1v1h-1zM4,3h1v1h-1zM13,3h1v1h-1zM4,4h10v1h-10zM5,5h1v1h-1zM12,5h1v1h-1zM4,6h1v1h-1zM13,6h1v1h-1zM4,7h1v1h-1zM13,7h1v1h-1zM4,8h1v1h-1zM13,8h1v1h-1zM4,9h1v1h-1zM13,9h1v1h-1zM5,10h1v1h-1zM12,10h1v1h-1zM6,11h1v1h-1zM11,11h1v1h-1zM7,12h1v1h-1zM10,12h1v1h-1zM8,13h2v1h-2z","","M9,2h2v1h-2zM9,3h2v1h-2z","M6,5h1v1h-1zM8,5h2v1h-2zM11,5h1v1h-1z","M7,5h1v1h-1zM10,5h1v1h-1zM5,6h1v1h-1zM12,6h1v1h-1zM6,8h1v1h-1zM9,8h1v1h-1zM6,9h1v1h-1zM11,9h1v1h-1zM7,10h4v1h-4zM8,11h2v1h-2z","","M5,1h2v1h-2zM5,2h2v1h-2zM11,2h2v1h-2zM5,3h2v1h-2zM11,3h2v1h-2z","M6,6h6v1h-6zM5,7h1v1h-1zM7,7h2v1h-2zM10,7h3v1h-3zM5,8h1v1h-1zM7,8h2v1h-2zM10,8h1v1h-1zM12,8h1v1h-1zM5,9h1v1h-1zM7,9h4v1h-4zM12,9h1v1h-1zM6,10h1v1h-1zM11,10h1v1h-1zM7,11h1v1h-1zM10,11h1v1h-1zM8,12h2v1h-2z","M9,1h2v1h-2zM7,2h1v1h-1zM7,3h2v1h-2z","M8,2h1v1h-1zM6,7h1v1h-1zM9,7h1v1h-1zM11,8h1v1h-1z",""],["M6,0h2v1h-2zM10,0h2v1h-2zM4,1h2v1h-2zM8,1h2v1h-2zM12,1h2v1h-2zM4,2h1v1h-1zM13,2h1v1h-1zM4,3h1v1h-1zM13,3h1v1h-1zM4,4h10v1h-10zM5,5h1v1h-1zM12,5h1v1h-1zM4,6h1v1h-1zM13,6h1v1h-1zM4,7h1v1h-1zM13,7h1v1h-1zM4,8h1v1h-1zM13,8h1v1h-1zM4,9h1v1h-1zM13,9h1v1h-1zM5,10h1v1h-1zM12,10h1v1h-1zM6,11h1v1h-1zM11,11h1v1h-1zM7,12h1v1h-1zM10,12h1v1h-1zM8,13h2v1h-2z","M11,2h1v1h-1zM11,3h1v1h-1z","M10,2h1v1h-1zM10,3h1v1h-1z","M6,5h1v1h-1zM8,5h2v1h-2zM11,5h1v1h-1z","M7,5h1v1h-1zM10,5h1v1h-1zM5,6h1v1h-1zM7,8h1v1h-1zM10,8h1v1h-1zM6,9h1v1h-1zM12,9h1v1h-1zM7,10h4v1h-4zM8,11h2v1h-2z","","M6,1h1v1h-1zM11,1h1v1h-1zM5,2h2v1h-2zM12,2h1v1h-1zM5,3h2v1h-2zM12,3h1v1h-1z","M6,6h7v1h-7zM5,7h2v1h-2zM8,7h2v1h-2zM11,7h2v1h-2zM6,8h1v1h-1zM8,8h2v1h-2zM11,8h1v1h-1zM5,9h1v1h-1zM7,9h5v1h-5zM6,10h1v1h-1zM11,10h1v1h-1zM7,11h1v1h-1zM10,11h1v1h-1zM8,12h2v1h-2z","M7,1h1v1h-1zM10,1h1v1h-1zM7,2h1v1h-1zM7,3h3v1h-3z","M8,2h2v1h-2zM7,7h1v1h-1zM10,7h1v1h-1zM5,8h1v1h-1zM12,8h1v1h-1z",""],["M5,0h1v1h-1zM7,0h2v1h-2zM11,0h2v1h-2zM4,1h1v1h-1zM6,1h1v1h-1zM9,1h2v1h-2zM13,1h1v1h-1zM4,2h1v1h-1zM13,2h1v1h-1zM4,3h1v1h-1zM13,3h1v1h-1zM4,4h10v1h-10zM5,5h1v1h-1zM12,5h1v1h-1zM4,6h1v1h-1zM13,6h1v1h-1zM4,7h1v1h-1zM13,7h1v1h-1zM4,8h1v1h-1zM13,8h1v1h-1zM4,9h1v1h-1zM13,9h1v1h-1zM5,10h1v1h-1zM12,10h1v1h-1zM6,11h1v1h-1zM11,11h1v1h-1zM7,12h1v1h-1zM10,12h1v1h-1zM8,13h2v1h-2z","M12,2h1v1h-1zM12,3h1v1h-1z","","M6,5h1v1h-1zM8,5h2v1h-2zM11,5h1v1h-1z","M7,5h1v1h-1zM10,5h1v1h-1zM5,6h1v1h-1zM12,6h1v1h-1zM8,8h1v1h-1zM11,8h1v1h-1zM6,9h1v1h-1zM11,9h1v1h-1zM7,10h4v1h-4zM8,11h2v1h-2z","","M5,1h1v1h-1zM11,1h2v1h-2zM5,2h2v1h-2zM11,2h1v1h-1zM5,3h2v1h-2zM11,3h1v1h-1z","M7,6h5v1h-5zM5,7h3v1h-3zM9,7h2v1h-2zM12,7h1v1h-1zM5,8h1v1h-1zM7,8h1v1h-1zM9,8h2v1h-2zM12,8h1v1h-1zM5,9h1v1h-1zM7,9h4v1h-4zM12,9h1v1h-1zM6,10h1v1h-1zM11,10h1v1h-1zM7,11h1v1h-1zM10,11h1v1h-1zM8,12h2v1h-2z","M7,1h2v1h-2zM7,2h1v1h-1zM10,2h1v1h-1zM7,3h4v1h-4z","M8,2h2v1h-2zM6,6h1v1h-1zM8,7h1v1h-1zM11,7h1v1h-1zM6,8h1v1h-1z",""],["M5,0h2v1h-2zM9,0h2v1h-2zM12,0h1v1h-1zM4,1h1v1h-1zM7,1h2v1h-2zM11,1h1v1h-1zM13,1h1v1h-1zM4,2h1v1h-1zM13,2h1v1h-1zM4,3h1v1h-1zM13,3h1v1h-1zM4,4h10v1h-10zM5,5h1v1h-1zM12,5h1v1h-1zM4,6h1v1h-1zM13,6h1v1h-1zM4,7h1v1h-1zM13,7h1v1h-1zM4,8h1v1h-1zM13,8h1v1h-1zM4,9h1v1h-1zM13,9h1v1h-1zM5,10h1v1h-1zM12,10h1v1h-1zM6,11h1v1h-1zM11,11h1v1h-1zM7,12h1v1h-1zM10,12h1v1h-1zM8,13h2v1h-2z","M5,2h1v1h-1zM5,3h1v1h-1z","","M6,5h1v1h-1zM8,5h2v1h-2zM11,5h1v1h-1z","M7,5h1v1h-1zM10,5h1v1h-1zM5,6h1v1h-1zM12,6h1v1h-1zM5,8h1v1h-1zM9,8h1v1h-1zM12,8h1v1h-1zM6,9h2v1h-2zM10,9h2v1h-2zM7,10h4v1h-4zM8,11h2v1h-2z","","M5,1h2v1h-2zM12,1h1v1h-1zM6,2h1v1h-1zM11,2h2v1h-2zM6,3h1v1h-1zM11,3h2v1h-2z","M8,6h4v1h-4zM6,7h3v1h-3zM10,7h2v1h-2zM6,8h1v1h-1zM8,8h1v1h-1zM10,8h2v1h-2zM5,9h1v1h-1zM8,9h2v1h-2zM12,9h1v1h-1zM6,10h1v1h-1zM11,10h1v1h-1zM7,11h1v1h-1zM10,11h1v1h-1zM8,12h2v1h-2z","M9,1h2v1h-2zM7,2h1v1h-1zM10,2h1v1h-1zM7,3h4v1h-4z","M8,2h2v1h-2zM6,6h2v1h-2zM5,7h1v1h-1zM9,7h1v1h-1zM12,7h1v1h-1zM7,8h1v1h-1z",""],["M6,0h2v1h-2zM10,0h2v1h-2zM4,1h2v1h-2zM8,1h2v1h-2zM12,1h2v1h-2zM4,2h1v1h-1zM13,2h1v1h-1zM4,3h1v1h-1zM13,3h1v1h-1zM4,4h10v1h-10zM5,5h1v1h-1zM12,5h1v1h-1zM4,6h1v1h-1zM13,6h1v1h-1zM4,7h1v1h-1zM13,7h1v1h-1zM4,8h1v1h-1zM13,8h1v1h-1zM4,9h1v1h-1zM13,9h1v1h-1zM5,10h1v1h-1zM12,10h1v1h-1zM6,11h1v1h-1zM11,11h1v1h-1zM7,12h1v1h-1zM10,12h1v1h-1zM8,13h2v1h-2z","M6,2h1v1h-1zM6,3h1v1h-1z","M7,2h1v1h-1zM7,3h1v1h-1z","M6,5h1v1h-1zM8,5h2v1h-2zM11,5h1v1h-1z","M7,5h1v1h-1zM10,5h1v1h-1zM5,6h1v1h-1zM11,6h2v1h-2zM6,8h1v1h-1zM10,8h1v1h-1zM6,9h1v1h-1zM8,9h1v1h-1zM10,9h3v1h-3zM7,10h4v1h-4zM8,11h2v1h-2z","","M6,1h1v1h-1zM11,1h1v1h-1zM5,2h1v1h-1zM11,2h2v1h-2zM5,3h1v1h-1zM11,3h2v1h-2z","M7,6h4v1h-4zM5,7h1v1h-1zM7,7h3v1h-3zM11,7h2v1h-2zM5,8h1v1h-1zM7,8h1v1h-1zM9,8h1v1h-1zM11,8h2v1h-2zM5,9h1v1h-1zM7,9h1v1h-1zM9,9h1v1h-1zM6,10h1v1h-1zM11,10h1v1h-1zM7,11h1v1h-1zM10,11h1v1h-1zM8,12h2v1h-2z","M7,1h1v1h-1zM10,1h1v1h-1zM10,2h1v1h-1zM8,3h3v1h-3z","M8,2h2v1h-2zM6,6h1v1h-1zM6,7h1v1h-1zM10,7h1v1h-1zM8,8h1v1h-1z",""],["M5,0h1v1h-1zM7,0h2v1h-2zM11,0h2v1h-2zM4,1h3v1h-3zM9,1h2v1h-2zM13,1h1v1h-1zM4,2h1v1h-1zM13,2h1v1h-1zM4,3h1v1h-1zM13,3h1v1h-1zM4,4h10v1h-10zM5,5h1v1h-1zM12,5h1v1h-1zM4,6h1v1h-1zM13,6h1v1h-1zM4,7h1v1h-1zM13,7h1v1h-1zM4,8h1v1h-1zM13,8h1v1h-1zM4,9h1v1h-1zM13,9h1v1h-1zM5,10h1v1h-1zM12,10h1v1h-1zM6,11h1v1h-1zM11,11h1v1h-1zM7,12h1v1h-1zM10,12h1v1h-1zM8,13h2v1h-2z","","M7,2h2v1h-2zM7,3h2v1h-2z","M6,5h1v1h-1zM8,5h2v1h-2zM11,5h1v1h-1z","M7,5h1v1h-1zM10,5h1v1h-1zM5,6h1v1h-1zM11,6h2v1h-2zM7,8h1v1h-1zM11,8h1v1h-1zM6,9h1v1h-1zM9,9h1v1h-1zM11,9h1v1h-1zM7,10h4v1h-4zM8,11h2v1h-2z","","M11,1h2v1h-2zM5,2h2v1h-2zM11,2h2v1h-2zM5,3h2v1h-2zM11,3h2v1h-2z","M7,6h4v1h-4zM5,7h2v1h-2zM8,7h3v1h-3zM12,7h1v1h-1zM5,8h2v1h-2zM8,8h1v1h-1zM10,8h1v1h-1zM12,8h1v1h-1zM5,9h1v1h-1zM7,9h2v1h-2zM10,9h1v1h-1zM12,9h1v1h-1zM6,10h1v1h-1zM11,10h1v1h-1zM7,11h1v1h-1zM10,11h1v1h-1zM8,12h2v1h-2z","M7,1h2v1h-2zM10,2h1v1h-1zM9,3h2v1h-2z","M9,2h1v1h-1zM6,6h1v1h-1zM7,7h1v1h-1zM11,7h1v1h-1zM9,8h1v1h-1z",""],["M5,0h1v1h-1zM8,0h2v1h-2zM12,0h1v1h-1zM4,1h1v1h-1zM6,1h2v1h-2zM10,1h2v1h-2zM13,1h1v1h-1zM4,2h1v1h-1zM13,2h1v1h-1zM4,3h1v1h-1zM13,3h1v1h-1zM4,4h10v1h-10zM5,5h1v1h-1zM12,5h1v1h-1zM4,6h1v1h-1zM13,6h1v1h-1zM4,7h1v1h-1zM13,7h1v1h-1zM4,8h1v1h-1zM13,8h1v1h-1zM4,9h1v1h-1zM13,9h1v1h-1zM5,10h1v1h-1zM12,10h1v1h-1zM6,11h1v1h-1zM11,11h1v1h-1zM7,12h1v1h-1zM10,12h1v1h-1zM8,13h2v1h-2z","","","","","M8,1h2v1h-2zM5,2h3v1h-3zM10,2h3v1h-3zM5,3h3v1h-3zM10,3h3v1h-3zM6,6h6v1h-6zM6,7h6v1h-6zM6,8h6v1h-6zM6,9h6v1h-6zM7,10h4v1h-4zM8,11h2v1h-2z","","","","","M5,1h1v1h-1zM12,1h1v1h-1zM8,2h2v1h-2zM8,3h2v1h-2zM6,5h6v1h-6zM5,6h1v1h-1zM12,6h1v1h-1zM5,7h1v1h-1zM12,7h1v1h-1zM5,8h1v1h-1zM12,8h1v1h-1zM5,9h1v1h-1zM12,9h1v1h-1zM6,10h1v1h-1zM11,10h1v1h-1zM7,11h1v1h-1zM10,11h1v1h-1zM8,12h2v1h-2z"]]},"platinum":{"w":20,"h":18,"ms":100,"loop":[0,1,2,3,4,5,6,7,0,1,2,3,4,5,6,7,0,1,2,3,4,5,6,7,0,1,2,3,4,5,6,7,8,9],"palette":["#000000","#5b5a77","#7299ba","#897bb6","#90adae","#9100c6","#d4ffff","#f1cff4","#ffffff"],"frames":[["M3,0h3v1h-3zM9,0h2v1h-2zM14,0h3v1h-3zM3,1h1v1h-1zM6,1h1v1h-1zM8,1h1v1h-1zM11,1h1v1h-1zM13,1h1v1h-1zM16,1h1v1h-1zM3,2h1v1h-1zM7,2h1v1h-1zM12,2h1v1h-1zM16,2h1v1h-1zM3,3h1v1h-1zM16,3h1v1h-1zM3,4h1v1h-1zM16,4h1v1h-1zM3,5h1v1h-1zM16,5h1v1h-1zM4,6h12v1h-12zM5,7h1v1h-1zM14,7h1v1h-1zM4,8h1v1h-1zM15,8h1v1h-1zM4,9h1v1h-1zM15,9h1v1h-1zM4,10h1v1h-1zM15,10h1v1h-1zM4,11h1v1h-1zM15,11h1v1h-1zM5,12h1v1h-1zM14,12h1v1h-1zM6,13h1v1h-1zM13,13h1v1h-1zM7,14h1v1h-1zM12,14h1v1h-1zM8,15h1v1h-1zM11,15h1v1h-1zM9,16h2v1h-2z","M4,3h1v1h-1zM15,3h1v1h-1zM4,4h1v1h-1zM15,4h1v1h-1zM4,5h2v1h-2zM14,5h2v1h-2zM6,7h8v1h-8z","","M4,1h1v1h-1zM15,1h1v1h-1zM4,2h1v1h-1zM15,2h1v1h-1zM5,4h1v1h-1zM14,4h1v1h-1zM6,5h1v1h-1zM9,5h2v1h-2zM13,5h1v1h-1zM5,8h2v1h-2zM12,8h3v1h-3zM5,10h1v1h-1zM7,10h1v1h-1zM12,10h1v1h-1zM14,10h1v1h-1zM6,11h1v1h-1zM9,11h1v1h-1zM13,11h1v1h-1zM7,12h1v1h-1zM11,12h2v1h-2zM8,13h4v1h-4zM9,14h2v1h-2z","M9,2h2v1h-2zM6,3h1v1h-1zM13,3h1v1h-1zM6,4h2v1h-2zM12,4h2v1h-2zM7,5h2v1h-2zM11,5h2v1h-2zM8,8h3v1h-3zM6,9h1v1h-1zM8,9h4v1h-4zM13,9h1v1h-1zM6,10h1v1h-1zM8,10h1v1h-1zM10,10h2v1h-2zM13,10h1v1h-1zM5,11h1v1h-1zM7,11h2v1h-2zM10,11h1v1h-1zM12,11h1v1h-1zM14,11h1v1h-1zM8,12h3v1h-3z","M8,3h4v1h-4zM8,4h4v1h-4z","M9,1h2v1h-2zM14,1h1v1h-1zM6,2h1v1h-1zM13,2h1v1h-1zM5,3h1v1h-1zM12,3h1v1h-1zM7,8h1v1h-1zM11,8h1v1h-1zM5,9h1v1h-1zM14,9h1v1h-1zM6,12h1v1h-1zM13,12h1v1h-1zM11,14h1v1h-1zM10,15h1v1h-1z","M5,1h1v1h-1zM5,2h1v1h-1zM8,2h1v1h-1zM11,2h1v1h-1zM14,2h1v1h-1zM7,3h1v1h-1zM14,3h1v1h-1zM7,9h1v1h-1zM12,9h1v1h-1zM9,10h1v1h-1zM11,11h1v1h-1zM7,13h1v1h-1zM12,13h1v1h-1zM8,14h1v1h-1zM9,15h1v1h-1z",""],["M4,0h3v1h-3zM10,0h2v1h-2zM15,0h1v1h-1zM3,1h1v1h-1zM7,1h1v1h-1zM9,1h1v1h-1zM12,1h1v1h-1zM14,1h1v1h-1zM16,1h1v1h-1zM3,2h1v1h-1zM8,2h1v1h-1zM13,2h1v1h-1zM16,2h1v1h-1zM3,3h1v1h-1zM16,3h1v1h-1zM3,4h1v1h-1zM16,4h1v1h-1zM3,5h1v1h-1zM16,5h1v1h-1zM4,6h12v1h-12zM5,7h1v1h-1zM14,7h1v1h-1zM4,8h1v1h-1zM15,8h1v1h-1zM4,9h1v1h-1zM15,9h1v1h-1zM4,10h1v1h-1zM15,10h1v1h-1zM4,11h1v1h-1zM15,11h1v1h-1zM5,12h1v1h-1zM14,12h1v1h-1zM6,13h1v1h-1zM13,13h1v1h-1zM7,14h1v1h-1zM12,14h1v1h-1zM8,15h1v1h-1zM11,15h1v1h-1zM9,16h2v1h-2z","M4,3h1v1h-1zM5,4h1v1h-1zM15,4h1v1h-1zM4,5h3v1h-3zM14,5h2v1h-2zM6,7h8v1h-8z","","M4,1h2v1h-2zM4,2h1v1h-1zM4,4h1v1h-1zM6,4h1v1h-1zM14,4h1v1h-1zM7,5h1v1h-1zM10,5h2v1h-2zM13,5h1v1h-1zM5,8h2v1h-2zM13,8h2v1h-2zM6,10h1v1h-1zM8,10h1v1h-1zM13,10h1v1h-1zM5,11h1v1h-1zM7,11h1v1h-1zM10,11h1v1h-1zM6,12h1v1h-1zM8,12h1v1h-1zM12,12h2v1h-2zM8,13h4v1h-4zM9,14h2v1h-2z","M11,2h1v1h-1zM6,3h2v1h-2zM9,3h2v1h-2zM14,3h2v1h-2zM7,4h2v1h-2zM13,4h1v1h-1zM8,5h2v1h-2zM12,5h1v1h-1zM8,8h4v1h-4zM6,9h2v1h-2zM9,9h4v1h-4zM14,9h1v1h-1zM5,10h1v1h-1zM7,10h1v1h-1zM9,10h1v1h-1zM11,10h2v1h-2zM14,10h1v1h-1zM6,11h1v1h-1zM8,11h2v1h-2zM11,11h1v1h-1zM13,11h1v1h-1zM9,12h3v1h-3z","M11,3h2v1h-2zM10,4h3v1h-3z","M10,1h2v1h-2zM15,1h1v1h-1zM6,2h2v1h-2zM14,2h1v1h-1zM5,3h1v1h-1zM13,3h1v1h-1zM9,4h1v1h-1zM7,8h1v1h-1zM12,8h1v1h-1zM5,9h1v1h-1zM14,11h1v1h-1zM7,12h1v1h-1zM12,13h1v1h-1zM11,14h1v1h-1z","M6,1h1v1h-1zM5,2h1v1h-1zM9,2h2v1h-2zM12,2h1v1h-1zM15,2h1v1h-1zM8,3h1v1h-1zM8,9h1v1h-1zM13,9h1v1h-1zM10,10h1v1h-1zM12,11h1v1h-1zM7,13h1v1h-1zM8,14h1v1h-1zM9,15h2v1h-2z",""],["M5,0h3v1h-3zM11,0h4v1h-4zM4,1h1v1h-1zM8,1h1v1h-1zM10,1h1v1h-1zM15,1h1v1h-1zM3,2h1v1h-1zM9,2h1v1h-1zM16,2h1v1h-1zM3,3h1v1h-1zM16,3h1v1h-1zM3,4h1v1h-1zM16,4h1v1h-1zM3,5h1v1h-1zM16,5h1v1h-1zM4,6h12v1h-12zM5,7h1v1h-1zM14,7h1v1h-1zM4,8h1v1h-1zM15,8h1v1h-1zM4,9h1v1h-1zM15,9h1v1h-1zM4,10h1v1h-1zM15,10h1v1h-1zM4,11h1v1h-1zM15,11h1v1h-1zM5,12h1v1h-1zM14,12h1v1h-1zM6,13h1v1h-1zM13,13h1v1h-1zM7,14h1v1h-1zM12,14h1v1h-1zM8,15h1v1h-1zM11,15h1v1h-1zM9,16h2v1h-2z","M6,4h1v1h-1zM5,5h3v1h-3zM15,5h1v1h-1zM6,7h8v1h-8z","","M6,1h1v1h-1zM5,2h1v1h-1zM4,3h1v1h-1zM5,4h1v1h-1zM7,4h1v1h-1zM15,4h1v1h-1zM4,5h1v1h-1zM8,5h2v1h-2zM12,5h2v1h-2zM5,8h2v1h-2zM13,8h2v1h-2zM7,10h1v1h-1zM9,10h1v1h-1zM14,10h1v1h-1zM5,11h1v1h-1zM8,11h1v1h-1zM11,11h1v1h-1zM6,12h1v1h-1zM9,12h1v1h-1zM13,12h1v1h-1zM8,13h4v1h-4zM9,14h2v1h-2z","M12,1h1v1h-1zM13,2h2v1h-2zM5,3h1v1h-1zM7,3h2v1h-2zM11,3h2v1h-2zM15,3h1v1h-1zM8,4h3v1h-3zM12,4h1v1h-1zM10,5h2v1h-2zM14,5h1v1h-1zM8,8h4v1h-4zM6,9h3v1h-3zM10,9h4v1h-4zM5,10h2v1h-2zM8,10h1v1h-1zM10,10h1v1h-1zM12,10h2v1h-2zM7,11h1v1h-1zM9,11h2v1h-2zM12,11h1v1h-1zM14,11h1v1h-1zM7,12h2v1h-2zM11,12h2v1h-2z","M13,3h2v1h-2zM13,4h2v1h-2z","M5,1h1v1h-1zM11,1h1v1h-1zM13,1h2v1h-2zM7,2h2v1h-2zM10,2h1v1h-1zM6,3h1v1h-1zM4,4h1v1h-1zM11,4h1v1h-1zM7,8h1v1h-1zM12,8h1v1h-1zM5,9h1v1h-1zM6,11h1v1h-1zM10,12h1v1h-1zM7,13h1v1h-1zM12,13h1v1h-1zM11,14h1v1h-1z","M7,1h1v1h-1zM4,2h1v1h-1zM6,2h1v1h-1zM11,2h2v1h-2zM15,2h1v1h-1zM9,3h2v1h-2zM9,9h1v1h-1zM14,9h1v1h-1zM11,10h1v1h-1zM13,11h1v1h-1zM8,14h1v1h-1zM9,15h2v1h-2z",""],["M7,0h3v1h-3zM11,0h5v1h-5zM4,1h1v1h-1zM6,1h1v1h-1zM10,1h1v1h-1zM12,1h1v1h-1zM16,1h1v1h-1zM3,2h1v1h-1zM5,2h1v1h-1zM11,2h1v1h-1zM16,2h1v1h-1zM3,3h1v1h-1zM16,3h1v1h-1zM3,4h1v1h-1zM16,4h1v1h-1zM3,5h1v1h-1zM16,5h1v1h-1zM4,6h12v1h-12zM5,7h1v1h-1zM14,7h1v1h-1zM4,8h1v1h-1zM15,8h1v1h-1zM4,9h1v1h-1zM15,9h1v1h-1zM4,10h1v1h-1zM15,10h1v1h-1zM4,11h1v1h-1zM15,11h1v1h-1zM5,12h1v1h-1zM14,12h1v1h-1zM6,13h1v1h-1zM13,13h1v1h-1zM7,14h1v1h-1zM12,14h1v1h-1zM8,15h1v1h-1zM11,15h1v1h-1zM9,16h2v1h-2z","M8,4h1v1h-1zM7,5h3v1h-3zM6,7h8v1h-8z","","M7,1h1v1h-1zM6,2h1v1h-1zM7,4h1v1h-1zM9,4h1v1h-1zM5,5h2v1h-2zM10,5h2v1h-2zM14,5h2v1h-2zM5,8h2v1h-2zM13,8h2v1h-2zM9,9h1v1h-1zM6,10h1v1h-1zM8,10h1v1h-1zM11,10h1v1h-1zM9,11h1v1h-1zM13,11h1v1h-1zM6,12h2v1h-2zM10,12h1v1h-1zM8,13h4v1h-4zM9,14h2v1h-2z","M13,1h1v1h-1zM8,2h1v1h-1zM14,2h1v1h-1zM4,3h1v1h-1zM6,3h2v1h-2zM9,3h1v1h-1zM12,3h1v1h-1zM14,3h1v1h-1zM5,4h1v1h-1zM10,4h2v1h-2zM13,4h1v1h-1zM4,5h1v1h-1zM12,5h2v1h-2zM8,8h4v1h-4zM5,9h1v1h-1zM7,9h2v1h-2zM10,9h1v1h-1zM12,9h3v1h-3zM5,10h1v1h-1zM7,10h1v1h-1zM9,10h1v1h-1zM12,10h1v1h-1zM6,11h1v1h-1zM8,11h1v1h-1zM10,11h3v1h-3zM14,11h1v1h-1zM8,12h1v1h-1zM11,12h3v1h-3z","M15,3h1v1h-1zM14,4h2v1h-2z","M11,1h1v1h-1zM14,1h2v1h-2zM9,2h2v1h-2zM5,3h1v1h-1zM8,3h1v1h-1zM13,3h1v1h-1zM4,4h1v1h-1zM6,4h1v1h-1zM12,4h1v1h-1zM7,8h1v1h-1zM12,8h1v1h-1zM10,10h1v1h-1zM14,10h1v1h-1zM5,11h1v1h-1zM9,12h1v1h-1zM7,13h1v1h-1zM12,13h1v1h-1z","M8,1h2v1h-2zM4,2h1v1h-1zM7,2h1v1h-1zM12,2h2v1h-2zM15,2h1v1h-1zM10,3h2v1h-2zM6,9h1v1h-1zM11,9h1v1h-1zM13,10h1v1h-1zM7,11h1v1h-1zM8,14h1v1h-1zM11,14h1v1h-1zM9,15h2v1h-2z",""],["M5,0h1v1h-1zM9,0h2v1h-2zM14,0h1v1h-1zM4,1h1v1h-1zM6,1h1v1h-1zM8,1h1v1h-1zM11,1h1v1h-1zM13,1h1v1h-1zM15,1h1v1h-1zM3,2h1v1h-1zM7,2h1v1h-1zM12,2h1v1h-1zM16,2h1v1h-1zM3,3h1v1h-1zM16,3h1v1h-1zM3,4h1v1h-1zM16,4h1v1h-1zM3,5h1v1h-1zM16,5h1v1h-1zM4,6h12v1h-12zM5,7h1v1h-1zM14,7h1v1h-1zM4,8h1v1h-1zM15,8h1v1h-1zM4,9h1v1h-1zM15,9h1v1h-1zM4,10h1v1h-1zM15,10h1v1h-1zM4,11h1v1h-1zM15,11h1v1h-1zM5,12h1v1h-1zM14,12h1v1h-1zM6,13h1v1h-1zM13,13h1v1h-1zM7,14h1v1h-1zM12,14h1v1h-1zM8,15h1v1h-1zM11,15h1v1h-1zM9,16h2v1h-2z","M9,4h2v1h-2zM8,5h4v1h-4zM6,7h8v1h-8z","","M8,4h1v1h-1zM11,4h1v1h-1zM4,5h1v1h-1zM6,5h2v1h-2zM12,5h2v1h-2zM15,5h1v1h-1zM5,8h2v1h-2zM13,8h2v1h-2zM9,9h1v1h-1zM7,10h1v1h-1zM10,10h1v1h-1zM12,10h1v1h-1zM9,11h1v1h-1zM14,11h1v1h-1zM7,12h2v1h-2zM11,12h1v1h-1zM8,13h4v1h-4zM9,14h2v1h-2z","M9,2h2v1h-2zM5,3h1v1h-1zM8,3h1v1h-1zM11,3h1v1h-1zM14,3h1v1h-1zM6,4h2v1h-2zM12,4h2v1h-2zM5,5h1v1h-1zM14,5h1v1h-1zM8,8h4v1h-4zM5,9h2v1h-2zM8,9h1v1h-1zM10,9h2v1h-2zM13,9h2v1h-2zM6,10h1v1h-1zM8,10h2v1h-2zM13,10h1v1h-1zM5,11h1v1h-1zM7,11h1v1h-1zM10,11h4v1h-4zM6,12h1v1h-1zM9,12h1v1h-1zM12,12h2v1h-2z","M4,3h1v1h-1zM15,3h1v1h-1zM4,4h1v1h-1zM15,4h1v1h-1z","M5,1h1v1h-1zM14,1h1v1h-1zM6,2h1v1h-1zM8,2h1v1h-1zM13,2h1v1h-1zM10,3h1v1h-1zM5,4h1v1h-1zM14,4h1v1h-1zM7,8h1v1h-1zM12,8h1v1h-1zM5,10h1v1h-1zM11,10h1v1h-1zM6,11h1v1h-1zM10,12h1v1h-1zM7,13h1v1h-1zM12,13h1v1h-1zM8,14h1v1h-1z","M9,1h2v1h-2zM4,2h2v1h-2zM11,2h1v1h-1zM14,2h2v1h-2zM6,3h2v1h-2zM9,3h1v1h-1zM12,3h2v1h-2zM7,9h1v1h-1zM12,9h1v1h-1zM14,10h1v1h-1zM8,11h1v1h-1zM11,14h1v1h-1zM9,15h2v1h-2z",""],["M4,0h5v1h-5zM10,0h3v1h-3zM3,1h1v1h-1zM7,1h1v1h-1zM9,1h1v1h-1zM13,1h1v1h-1zM15,1h1v1h-1zM3,2h1v1h-1zM8,2h1v1h-1zM14,2h1v1h-1zM16,2h1v1h-1zM3,3h1v1h-1zM16,3h1v1h-1zM3,4h1v1h-1zM16,4h1v1h-1zM3,5h1v1h-1zM16,5h1v1h-1zM4,6h12v1h-12zM5,7h1v1h-1zM14,7h1v1h-1zM4,8h1v1h-1zM15,8h1v1h-1zM4,9h1v1h-1zM15,9h1v1h-1zM4,10h1v1h-1zM15,10h1v1h-1zM4,11h1v1h-1zM15,11h1v1h-1zM5,12h1v1h-1zM14,12h1v1h-1zM6,13h1v1h-1zM13,13h1v1h-1zM7,14h1v1h-1zM12,14h1v1h-1zM8,15h1v1h-1zM11,15h1v1h-1zM9,16h2v1h-2z","M11,4h1v1h-1zM10,5h3v1h-3zM6,7h8v1h-8z","","M12,1h1v1h-1zM13,2h1v1h-1zM10,4h1v1h-1zM12,4h1v1h-1zM4,5h2v1h-2zM8,5h2v1h-2zM13,5h2v1h-2zM5,8h2v1h-2zM13,8h2v1h-2zM10,9h1v1h-1zM8,10h1v1h-1zM11,10h1v1h-1zM13,10h1v1h-1zM5,11h1v1h-1zM10,11h1v1h-1zM8,12h2v1h-2zM12,12h1v1h-1zM8,13h4v1h-4zM9,14h2v1h-2z","M6,1h1v1h-1zM5,2h1v1h-1zM11,2h1v1h-1zM5,3h1v1h-1zM7,3h1v1h-1zM10,3h1v1h-1zM12,3h2v1h-2zM15,3h1v1h-1zM6,4h1v1h-1zM8,4h2v1h-2zM14,4h1v1h-1zM6,5h2v1h-2zM15,5h1v1h-1zM8,8h4v1h-4zM5,9h3v1h-3zM9,9h1v1h-1zM11,9h2v1h-2zM14,9h1v1h-1zM6,10h1v1h-1zM9,10h2v1h-2zM12,10h1v1h-1zM6,11h3v1h-3zM11,11h4v1h-4zM7,12h1v1h-1zM10,12h2v1h-2zM13,12h1v1h-1z","M4,3h1v1h-1zM4,4h2v1h-2z","M4,1h2v1h-2zM8,1h1v1h-1zM9,2h2v1h-2zM6,3h1v1h-1zM11,3h1v1h-1zM14,3h1v1h-1zM7,4h1v1h-1zM13,4h1v1h-1zM15,4h1v1h-1zM7,8h1v1h-1zM12,8h1v1h-1zM7,10h1v1h-1zM14,10h1v1h-1zM6,12h1v1h-1zM7,13h1v1h-1zM8,14h1v1h-1z","M10,1h2v1h-2zM4,2h1v1h-1zM6,2h2v1h-2zM12,2h1v1h-1zM15,2h1v1h-1zM8,3h2v1h-2zM8,9h1v1h-1zM13,9h1v1h-1zM5,10h1v1h-1zM9,11h1v1h-1zM12,13h1v1h-1zM11,14h1v1h-1zM9,15h2v1h-2z",""],["M5,0h4v1h-4zM12,0h3v1h-3zM4,1h1v1h-1zM9,1h1v1h-1zM11,1h1v1h-1zM15,1h1v1h-1zM3,2h1v1h-1zM10,2h1v1h-1zM16,2h1v1h-1zM3,3h1v1h-1zM16,3h1v1h-1zM3,4h1v1h-1zM16,4h1v1h-1zM3,5h1v1h-1zM16,5h1v1h-1zM4,6h12v1h-12zM5,7h1v1h-1zM14,7h1v1h-1zM4,8h1v1h-1zM15,8h1v1h-1zM4,9h1v1h-1zM15,9h1v1h-1zM4,10h1v1h-1zM15,10h1v1h-1zM4,11h1v1h-1zM15,11h1v1h-1zM5,12h1v1h-1zM14,12h1v1h-1zM6,13h1v1h-1zM13,13h1v1h-1zM7,14h1v1h-1zM12,14h1v1h-1zM8,15h1v1h-1zM11,15h1v1h-1zM9,16h2v1h-2z","M13,4h1v1h-1zM4,5h1v1h-1zM12,5h3v1h-3zM6,7h8v1h-8z","","M13,1h1v1h-1zM14,2h1v1h-1zM15,3h1v1h-1zM4,4h1v1h-1zM12,4h1v1h-1zM14,4h1v1h-1zM6,5h2v1h-2zM10,5h2v1h-2zM15,5h1v1h-1zM5,8h2v1h-2zM13,8h2v1h-2zM11,9h1v1h-1zM5,10h1v1h-1zM10,10h1v1h-1zM12,10h1v1h-1zM7,11h1v1h-1zM11,11h1v1h-1zM9,12h2v1h-2zM13,12h1v1h-1zM8,13h4v1h-4zM9,14h2v1h-2z","M7,1h1v1h-1zM5,2h2v1h-2zM4,3h1v1h-1zM7,3h2v1h-2zM11,3h2v1h-2zM14,3h1v1h-1zM7,4h1v1h-1zM9,4h3v1h-3zM5,5h1v1h-1zM8,5h2v1h-2zM8,8h4v1h-4zM6,9h4v1h-4zM12,9h2v1h-2zM6,10h1v1h-1zM8,10h2v1h-2zM11,10h1v1h-1zM13,10h2v1h-2zM5,11h2v1h-2zM8,11h1v1h-1zM10,11h1v1h-1zM13,11h2v1h-2zM6,12h2v1h-2zM11,12h2v1h-2z","M5,3h2v1h-2zM5,4h2v1h-2z","M5,1h2v1h-2zM8,1h1v1h-1zM14,1h1v1h-1zM9,2h1v1h-1zM11,2h2v1h-2zM13,3h1v1h-1zM8,4h1v1h-1zM15,4h1v1h-1zM7,8h1v1h-1zM12,8h1v1h-1zM14,9h1v1h-1zM12,11h1v1h-1zM8,12h1v1h-1zM8,14h1v1h-1zM9,15h1v1h-1z","M12,1h1v1h-1zM4,2h1v1h-1zM7,2h2v1h-2zM13,2h1v1h-1zM15,2h1v1h-1zM9,3h2v1h-2zM5,9h1v1h-1zM10,9h1v1h-1zM7,10h1v1h-1zM9,11h1v1h-1zM7,13h1v1h-1zM12,13h1v1h-1zM11,14h1v1h-1zM10,15h1v1h-1z",""],["M4,0h1v1h-1zM8,0h2v1h-2zM13,0h3v1h-3zM3,1h1v1h-1zM5,1h1v1h-1zM7,1h1v1h-1zM10,1h1v1h-1zM12,1h1v1h-1zM16,1h1v1h-1zM3,2h1v1h-1zM6,2h1v1h-1zM11,2h1v1h-1zM16,2h1v1h-1zM3,3h1v1h-1zM16,3h1v1h-1zM3,4h1v1h-1zM16,4h1v1h-1zM3,5h1v1h-1zM16,5h1v1h-1zM4,6h12v1h-12zM5,7h1v1h-1zM14,7h1v1h-1zM4,8h1v1h-1zM15,8h1v1h-1zM4,9h1v1h-1zM15,9h1v1h-1zM4,10h1v1h-1zM15,10h1v1h-1zM4,11h1v1h-1zM15,11h1v1h-1zM5,12h1v1h-1zM14,12h1v1h-1zM6,13h1v1h-1zM13,13h1v1h-1zM7,14h1v1h-1zM12,14h1v1h-1zM8,15h1v1h-1zM11,15h1v1h-1zM9,16h2v1h-2z","M15,3h1v1h-1zM4,4h1v1h-1zM14,4h1v1h-1zM4,5h2v1h-2zM13,5h3v1h-3zM6,7h8v1h-8z","","M14,1h2v1h-2zM15,2h1v1h-1zM5,4h1v1h-1zM13,4h1v1h-1zM15,4h1v1h-1zM6,5h1v1h-1zM8,5h2v1h-2zM12,5h1v1h-1zM5,8h2v1h-2zM12,8h3v1h-3zM12,9h1v1h-1zM6,10h1v1h-1zM11,10h1v1h-1zM13,10h1v1h-1zM8,11h1v1h-1zM12,11h1v1h-1zM6,12h1v1h-1zM10,12h2v1h-2zM8,13h4v1h-4zM9,14h2v1h-2z","M8,2h1v1h-1zM4,3h2v1h-2zM9,3h2v1h-2zM12,3h2v1h-2zM6,4h1v1h-1zM11,4h2v1h-2zM7,5h1v1h-1zM10,5h2v1h-2zM8,8h3v1h-3zM5,9h1v1h-1zM7,9h2v1h-2zM10,9h1v1h-1zM13,9h1v1h-1zM5,10h1v1h-1zM7,10h1v1h-1zM9,10h2v1h-2zM12,10h1v1h-1zM14,10h1v1h-1zM6,11h2v1h-2zM9,11h1v1h-1zM11,11h1v1h-1zM13,11h2v1h-2zM7,12h3v1h-3zM12,12h1v1h-1z","M7,3h2v1h-2zM7,4h3v1h-3z","M4,1h1v1h-1zM8,1h2v1h-2zM5,2h1v1h-1zM12,2h2v1h-2zM6,3h1v1h-1zM14,3h1v1h-1zM10,4h1v1h-1zM7,8h1v1h-1zM11,8h1v1h-1zM9,9h1v1h-1zM14,9h1v1h-1zM5,11h1v1h-1zM13,12h1v1h-1zM9,15h2v1h-2z","M13,1h1v1h-1zM4,2h1v1h-1zM7,2h1v1h-1zM9,2h2v1h-2zM14,2h1v1h-1zM11,3h1v1h-1zM6,9h1v1h-1zM11,9h1v1h-1zM8,10h1v1h-1zM10,11h1v1h-1zM7,13h1v1h-1zM12,13h1v1h-1zM8,14h1v1h-1zM11,14h1v1h-1z",""],["M3,0h3v1h-3zM9,0h2v1h-2zM14,0h3v1h-3zM3,1h1v1h-1zM6,1h1v1h-1zM8,1h1v1h-1zM11,1h1v1h-1zM13,1h1v1h-1zM16,1h1v1h-1zM3,2h1v1h-1zM7,2h1v1h-1zM12,2h1v1h-1zM16,2h1v1h-1zM3,3h1v1h-1zM16,3h1v1h-1zM3,4h1v1h-1zM16,4h1v1h-1zM3,5h1v1h-1zM16,5h1v1h-1zM4,6h12v1h-12zM5,7h1v1h-1zM14,7h1v1h-1zM4,8h1v1h-1zM15,8h1v1h-1zM4,9h1v1h-1zM15,9h1v1h-1zM4,10h1v1h-1zM15,10h1v1h-1zM4,11h1v1h-1zM15,11h1v1h-1zM5,12h1v1h-1zM14,12h1v1h-1zM6,13h1v1h-1zM13,13h1v1h-1zM7,14h1v1h-1zM12,14h1v1h-1zM8,15h1v1h-1zM11,15h1v1h-1zM9,16h2v1h-2z","","M4,1h2v1h-2zM9,1h2v1h-2zM14,1h2v1h-2zM4,2h1v1h-1zM15,2h1v1h-1zM8,3h4v1h-4zM8,4h4v1h-4zM4,5h1v1h-1zM15,5h1v1h-1zM6,7h1v1h-1zM8,7h4v1h-4zM13,7h1v1h-1zM5,8h1v1h-1zM14,8h1v1h-1zM5,9h1v1h-1zM14,9h1v1h-1zM5,10h1v1h-1zM14,10h1v1h-1zM5,11h1v1h-1zM14,11h1v1h-1zM6,12h1v1h-1zM13,12h1v1h-1zM7,13h1v1h-1zM12,13h1v1h-1zM8,14h1v1h-1zM11,14h1v1h-1zM9,15h2v1h-2z","","","","","","M5,2h2v1h-2zM8,2h4v1h-4zM13,2h2v1h-2zM4,3h4v1h-4zM12,3h4v1h-4zM4,4h4v1h-4zM12,4h4v1h-4zM5,5h10v1h-10zM7,7h1v1h-1zM12,7h1v1h-1zM6,8h8v1h-8zM6,9h8v1h-8zM6,10h8v1h-8zM6,11h8v1h-8zM7,12h6v1h-6zM8,13h4v1h-4zM9,14h2v1h-2z"],["M3,1h3v1h-3zM9,1h2v1h-2zM14,1h3v1h-3zM3,2h1v1h-1zM6,2h3v1h-3zM11,2h3v1h-3zM16,2h1v1h-1zM3,3h1v1h-1zM7,3h1v1h-1zM12,3h1v1h-1zM16,3h1v1h-1zM3,4h1v1h-1zM16,4h1v1h-1zM3,5h1v1h-1zM16,5h1v1h-1zM3,6h1v1h-1zM16,6h1v1h-1zM4,7h12v1h-12zM4,8h2v1h-2zM14,8h2v1h-2zM4,9h1v1h-1zM15,9h1v1h-1zM4,10h1v1h-1zM15,10h1v1h-1zM4,11h1v1h-1zM15,11h1v1h-1zM4,12h1v1h-1zM15,12h1v1h-1zM5,13h1v1h-1zM14,13h1v1h-1zM6,14h1v1h-1zM13,14h1v1h-1zM7,15h1v1h-1zM12,15h1v1h-1zM8,16h1v1h-1zM11,16h1v1h-1zM9,17h2v1h-2z","","M4,2h2v1h-2zM9,2h2v1h-2zM14,2h2v1h-2zM4,3h1v1h-1zM15,3h1v1h-1zM4,4h1v1h-1zM8,4h4v1h-4zM15,4h1v1h-1zM4,5h1v1h-1zM8,5h4v1h-4zM15,5h1v1h-1zM4,6h2v1h-2zM8,6h4v1h-4zM14,6h2v1h-2zM6,8h8v1h-8zM5,9h10v1h-10zM5,10h4v1h-4zM11,10h4v1h-4zM5,11h3v1h-3zM12,11h3v1h-3zM5,12h3v1h-3zM12,12h3v1h-3zM6,13h3v1h-3zM11,13h3v1h-3zM7,14h6v1h-6zM8,15h4v1h-4zM9,16h2v1h-2z","","","","","","M5,3h2v1h-2zM8,3h4v1h-4zM13,3h2v1h-2zM5,4h3v1h-3zM12,4h3v1h-3zM5,5h3v1h-3zM12,5h3v1h-3zM6,6h2v1h-2zM12,6h2v1h-2zM9,10h2v1h-2zM8,11h4v1h-4zM8,12h4v1h-4zM9,13h2v1h-2z"]]}};

  const COPY = {
    kicker: {
      'zh-CN': 'CELESTE · 金草莓榜单',
      'en-US': 'CELESTE · GOLDEN STRAWBERRY',
    },
    quote: {
      'zh-CN': '只需呼吸。',
      'en-US': 'Just breathe.',
    },
    pauseMotion: {
      'zh-CN': '暂停动效',
      'en-US': 'Pause FX',
    },
    resumeMotion: {
      'zh-CN': '恢复动效',
      'en-US': 'Resume FX',
    },
    tierPlatinum: {
      'zh-CN': '铂金',
      'en-US': 'Platinum',
    },
    tierGold: {
      'zh-CN': '金草莓',
      'en-US': 'Golden',
    },
    tierSilver: {
      'zh-CN': '银草莓',
      'en-US': 'Silver',
    },
  };

  const CARD_TIERS = [
    { sprite: 'platinum', tier: 'platinum', phase: 0 },
    { sprite: 'golden', tier: 'gold', phase: 7 },
    { sprite: 'silver', tier: 'silver', phase: 14 },
    { sprite: 'golden', tier: 'gold', phase: 21 },
  ];

  const SPARKLE_COLORS = ['#f6c453', '#fef08a', '#c084fc', '#90caf9', '#ffffff'];

  let mounted = false;
  let currentContext = null;
  let lastPage = null;
  let motionPaused = false;

  let atmosphere = null;
  let sparkleLayer = null;
  let headerBerry = null;
  let headerHud = null;
  let motionButton = null;
  let brandBerry = null;
  let loginBerry = null;
  let dashboardHero = null;
  let heroKicker = null;
  let heroQuote = null;
  let heroTierLabels = [];

  let connectionSource = null;
  let connectionObserver = null;
  let cardObserver = null;
  let cardFrame = null;
  let rafId = null;
  let animEpoch = 0;

  let reducedMotionQuery = null;
  let onReducedMotionChange = null;
  let onVisibilityChange = null;
  let onDocumentClick = null;

  const berries = new Set();
  const pendingTimers = new Set();
  const activeAnimations = new Set();
  let revealNodes = [];
  let revealTimer = null;

  function localize(key) {
    const entry = COPY[key];
    if (!entry) return '';
    return currentContext ? currentContext.localize(entry) : entry['zh-CN'];
  }

  function isMotionReduced() {
    return Boolean(reducedMotionQuery?.matches);
  }

  function motionScale() {
    const raw = getComputedStyle(document.documentElement)
      .getPropertyValue('--motion-scale')
      .trim();
    const num = Number.parseFloat(raw);
    return Number.isFinite(num) && num >= 0 ? num : 1;
  }

  function shouldAnimate() {
    return mounted && !motionPaused && !isMotionReduced() && !document.hidden && motionScale() > 0;
  }

  function applySpriteFrame(instance, frameIndex) {
    if (instance.currentFrame === frameIndex) return;
    const spec = SPRITES[instance.kind];
    const paths = spec.frames[frameIndex] || spec.frames[0];
    for (let i = 0; i < instance.paths.length; i += 1) {
      const d = paths[i] || '';
      if (instance.paths[i].getAttribute('d') !== d) {
        instance.paths[i].setAttribute('d', d);
      }
    }
    instance.currentFrame = frameIndex;
  }

  function pruneDisconnectedBerries() {
    for (const instance of berries) {
      if (!instance.wrap.isConnected) {
        berries.delete(instance);
      }
    }
  }

  function createBerry(kind, options = {}) {
    const spec = SPRITES[kind];
    const size = options.size || 20;
    const tier = options.tier || (kind === 'platinum' ? 'platinum' : kind === 'silver' ? 'silver' : 'gold');
    const wrap = document.createElement('span');
    wrap.className = 'gs-berry-badge' + (options.bob ? ' gs-berry-bob' : '') + (options.extraClass ? ` ${options.extraClass}` : '');
    wrap.dataset.gsTier = tier;
    wrap.dataset.gsBerry = kind;
    wrap.setAttribute('aria-hidden', 'true');

    const svg = document.createElementNS(SVG_NS, 'svg');
    svg.setAttribute('class', 'gs-berry-svg');
    svg.setAttribute('viewBox', `0 0 ${spec.w} ${spec.h}`);
    svg.setAttribute('width', String(Math.round((size * spec.w) / spec.h)));
    svg.setAttribute('height', String(size));
    svg.setAttribute('shape-rendering', 'crispEdges');
    svg.setAttribute('focusable', 'false');

    const paths = [];
    for (let i = 0; i < spec.palette.length; i += 1) {
      const path = document.createElementNS(SVG_NS, 'path');
      path.setAttribute('fill', spec.palette[i]);
      path.setAttribute('d', spec.frames[0][i] || '');
      svg.append(path);
      paths.push(path);
    }
    wrap.append(svg);

    const instance = {
      kind,
      wrap,
      paths,
      phase: options.phase || 0,
      currentFrame: 0,
    };
    berries.add(instance);
    return wrap;
  }

  function resetBerriesToIdle() {
    for (const instance of berries) {
      if (!instance.wrap.isConnected) {
        berries.delete(instance);
        continue;
      }
      applySpriteFrame(instance, 0);
    }
  }

  function stopSpriteLoop() {
    if (rafId !== null) {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
  }

  function tickSprites(timestamp) {
    if (!shouldAnimate()) {
      rafId = null;
      resetBerriesToIdle();
      return;
    }
    if (!animEpoch) animEpoch = timestamp;
    const scale = Math.max(0.2, motionScale());
    const elapsed = (timestamp - animEpoch) / scale;

    for (const instance of berries) {
      if (!instance.wrap.isConnected) {
        berries.delete(instance);
        continue;
      }
      const spec = SPRITES[instance.kind];
      const step = (Math.floor(elapsed / spec.ms) + instance.phase) % spec.loop.length;
      applySpriteFrame(instance, spec.loop[step]);
    }
    rafId = requestAnimationFrame(tickSprites);
  }

  function syncSpriteLoop() {
    if (shouldAnimate()) {
      if (rafId === null) {
        animEpoch = 0;
        rafId = requestAnimationFrame(tickSprites);
      }
    } else {
      stopSpriteLoop();
      resetBerriesToIdle();
    }
  }

  function syncMotionState() {
    document.body.dataset.gsMotion = motionPaused ? 'paused' : 'running';
    if (motionButton) {
      const label = localize(motionPaused ? 'resumeMotion' : 'pauseMotion');
      motionButton.textContent = label;
      motionButton.setAttribute('aria-label', label);
      motionButton.title = label;
    }
    syncSpriteLoop();
  }

  function detectConnectionState() {
    const text = connectionSource?.textContent?.trim() || '';
    if (text === '已连接' || text === 'Connected') return 'connected';
    if (
      text.includes('断开') ||
      text.includes('失败') ||
      /disconnect|failed|offline/i.test(text)
    ) {
      return 'offline';
    }
    return 'sync';
  }

  function syncConnectionState() {
    if (!connectionSource) return;
    connectionSource.dataset.gsState = detectConnectionState();
  }

  function observeConnection() {
    connectionSource = document.getElementById('connection');
    if (!connectionSource) return;
    syncConnectionState();
    connectionObserver = new MutationObserver(() => syncConnectionState());
    connectionObserver.observe(connectionSource, {
      childList: true,
      characterData: true,
      subtree: true,
    });
  }

  function decorateStatusCards() {
    pruneDisconnectedBerries();
    const cards = document.querySelectorAll('#status-cards .card');
    cards.forEach((card, index) => {
      if (card.querySelector('.gs-card-berry')) return;
      const spec = CARD_TIERS[index % CARD_TIERS.length];
      const badge = createBerry(spec.sprite, {
        size: 18,
        tier: spec.tier,
        phase: spec.phase,
        bob: true,
        extraClass: 'gs-card-berry',
      });
      card.append(badge);
    });
  }

  function observeStatusCards() {
    const host = document.getElementById('status-cards');
    if (!host || cardObserver) return;
    cardObserver = new MutationObserver(() => {
      if (cardFrame !== null) cancelAnimationFrame(cardFrame);
      cardFrame = requestAnimationFrame(() => {
        cardFrame = null;
        decorateStatusCards();
      });
    });
    cardObserver.observe(host, { childList: true });
    decorateStatusCards();
  }

  function buildDashboardHero() {
    const dashboard = document.getElementById('dashboard');
    if (!dashboard || dashboardHero) return;

    dashboardHero = document.createElement('section');
    dashboardHero.className = 'gs-dashboard-hero';
    dashboardHero.setAttribute('aria-label', 'Golden Strawberry');

    const main = document.createElement('div');
    main.className = 'gs-hero-main';

    const emblem = document.createElement('div');
    emblem.className = 'gs-hero-emblem';
    emblem.append(createBerry('golden', { size: 30, tier: 'gold', bob: true, phase: 0 }));

    const copyWrap = document.createElement('div');
    copyWrap.className = 'gs-hero-copy';

    heroKicker = document.createElement('span');
    heroKicker.className = 'gs-hero-kicker';

    heroQuote = document.createElement('p');
    heroQuote.className = 'gs-hero-quote';

    copyWrap.append(heroKicker, heroQuote);
    main.append(emblem, copyWrap);

    const tierGroup = document.createElement('div');
    tierGroup.className = 'gs-hero-berries';
    heroTierLabels = [];

    const tiers = [
      { sprite: 'platinum', tier: 'platinum', key: 'tierPlatinum', phase: 4 },
      { sprite: 'golden', tier: 'gold', key: 'tierGold', phase: 12 },
      { sprite: 'silver', tier: 'silver', key: 'tierSilver', phase: 20 },
    ];
    for (const item of tiers) {
      const pill = document.createElement('span');
      pill.className = 'gs-tier-pill';
      pill.dataset.gsTier = item.tier;
      pill.append(createBerry(item.sprite, { size: 16, tier: item.tier, phase: item.phase }));
      const label = document.createElement('span');
      pill.append(label);
      heroTierLabels.push({ key: item.key, node: label });
      tierGroup.append(pill);
    }

    dashboardHero.append(main, tierGroup);
    dashboard.prepend(dashboardHero);
  }

  function clearRevealState() {
    if (revealTimer !== null) {
      window.clearTimeout(revealTimer);
      pendingTimers.delete(revealTimer);
      revealTimer = null;
    }
    for (const node of revealNodes) {
      node.classList.remove('gs-reveal');
      node.style.removeProperty('--gs-stagger');
    }
    revealNodes = [];
  }

  function triggerPageReveal(pageId) {
    clearRevealState();
    if (!shouldAnimate() || !pageId || pageId === 'plugin-page') return;
    const section = document.getElementById(pageId);
    if (!section) return;
    const targets = [
      ...section.querySelectorAll(
        ':scope > .gs-dashboard-hero, :scope #status-cards .card, :scope .panel, :scope .account-card, :scope .plugin-card, :scope .theme-card, :scope .settings-card, :scope .settings-island-card'
      ),
    ].slice(0, 8);
    if (!targets.length) return;
    revealNodes = targets;
    targets.forEach((node, index) => {
      node.style.setProperty('--gs-stagger', String(index));
      node.classList.add('gs-reveal');
    });
    const duration = Math.round(680 * Math.max(0.25, motionScale()));
    revealTimer = window.setTimeout(() => {
      pendingTimers.delete(revealTimer);
      revealTimer = null;
      clearRevealState();
    }, duration);
    pendingTimers.add(revealTimer);
  }

  function spawnSparkles(x, y) {
    if (!sparkleLayer || !shouldAnimate()) return;
    if (typeof Element.prototype.animate !== 'function') return;
    const count = 8;
    const scale = Math.max(0.25, motionScale());
    const duration = Math.round(460 * scale);
    for (let i = 0; i < count; i += 1) {
      const dot = document.createElement('span');
      dot.className = 'gs-sparkle-dot';
      dot.style.background = SPARKLE_COLORS[i % SPARKLE_COLORS.length];
      dot.style.left = `${x}px`;
      dot.style.top = `${y}px`;
      sparkleLayer.append(dot);

      const angle = (Math.PI * 2 * i) / count + (i % 2 === 0 ? 0.14 : -0.14);
      const distance = 20 + (i % 3) * 11;
      const dx = Math.cos(angle) * distance;
      const dy = Math.sin(angle) * distance - 6;

      let cleaned = false;
      const cleanup = () => {
        if (cleaned) return;
        cleaned = true;
        dot.remove();
      };

      const anim = dot.animate(
        [
          { opacity: 1, transform: 'translate3d(0, 0, 0) scale(1.15) rotate(0deg)' },
          { opacity: 0, transform: `translate3d(${dx.toFixed(1)}px, ${dy.toFixed(1)}px, 0) scale(0.25) rotate(90deg)` },
        ],
        {
          duration,
          easing: 'cubic-bezier(0.22, 1, 0.36, 1)',
          fill: 'forwards',
        }
      );
      activeAnimations.add(anim);
      anim.onfinish = () => {
        activeAnimations.delete(anim);
        cleanup();
      };
      anim.oncancel = () => {
        activeAnimations.delete(anim);
        cleanup();
      };
      const fallback = window.setTimeout(() => {
        pendingTimers.delete(fallback);
        activeAnimations.delete(anim);
        cleanup();
      }, duration + 120);
      pendingTimers.add(fallback);
    }
  }

  function updateCopy() {
    if (heroKicker) heroKicker.textContent = localize('kicker');
    if (heroQuote) heroQuote.textContent = localize('quote');
    for (const item of heroTierLabels) {
      item.node.textContent = localize(item.key);
    }
    syncMotionState();
  }

  function render(context) {
    currentContext = context;
    updateCopy();
    syncConnectionState();
    decorateStatusCards();
    if (context.page && context.page !== lastPage) {
      lastPage = context.page;
      triggerPageReveal(context.page);
    }
  }

  function unmount() {
    mounted = false;
    stopSpriteLoop();
    clearRevealState();

    if (cardFrame !== null) {
      cancelAnimationFrame(cardFrame);
      cardFrame = null;
    }
    for (const timer of pendingTimers) {
      window.clearTimeout(timer);
    }
    pendingTimers.clear();

    for (const anim of activeAnimations) {
      try {
        anim.cancel();
      } catch {
        // Ignore already finished animations during teardown.
      }
    }
    activeAnimations.clear();

    cardObserver?.disconnect();
    cardObserver = null;
    connectionObserver?.disconnect();
    connectionObserver = null;

    if (onDocumentClick) {
      document.removeEventListener('click', onDocumentClick);
      onDocumentClick = null;
    }
    if (onVisibilityChange) {
      document.removeEventListener('visibilitychange', onVisibilityChange);
      onVisibilityChange = null;
    }
    if (reducedMotionQuery && onReducedMotionChange) {
      reducedMotionQuery.removeEventListener('change', onReducedMotionChange);
    }
    reducedMotionQuery = null;
    onReducedMotionChange = null;

    atmosphere?.remove();
    sparkleLayer?.remove();
    headerBerry?.remove();
    headerHud?.remove();
    brandBerry?.remove();
    loginBerry?.remove();
    dashboardHero?.remove();
    document.querySelectorAll('.gs-card-berry').forEach((node) => node.remove());

    if (connectionSource) {
      delete connectionSource.dataset.gsState;
    }
    delete document.body.dataset.gsMotion;

    berries.clear();
    atmosphere = null;
    sparkleLayer = null;
    headerBerry = null;
    headerHud = null;
    motionButton = null;
    brandBerry = null;
    loginBerry = null;
    dashboardHero = null;
    heroKicker = null;
    heroQuote = null;
    heroTierLabels = [];
    connectionSource = null;
    currentContext = null;
    lastPage = null;
    motionPaused = false;
    animEpoch = 0;
  }

  return {
    mount(context) {
      if (mounted) unmount();
      mounted = true;
      currentContext = context;
      motionPaused = false;

      atmosphere = document.createElement('div');
      atmosphere.className = 'gs-atmosphere';
      atmosphere.setAttribute('aria-hidden', 'true');
      for (const layerName of ['gs-snow-far', 'gs-snow-near', 'gs-stardust']) {
        const layer = document.createElement('span');
        layer.className = layerName;
        atmosphere.append(layer);
      }
      context.body.prepend(atmosphere);

      sparkleLayer = document.createElement('div');
      sparkleLayer.className = 'gs-sparkle-layer';
      sparkleLayer.setAttribute('aria-hidden', 'true');
      context.body.append(sparkleLayer);

      const pageTitle = document.getElementById('page-title');
      const pageHeading = pageTitle?.closest('.page-heading');
      if (pageHeading && pageTitle) {
        headerBerry = document.createElement('span');
        headerBerry.className = 'gs-header-berry';
        headerBerry.setAttribute('aria-hidden', 'true');
        headerBerry.append(createBerry('golden', { size: 22, tier: 'gold', bob: true, phase: 2 }));
        pageHeading.insertBefore(headerBerry, pageTitle);
      }

      const sidebarBrand = document.querySelector('#sidebar .brand-text strong');
      if (sidebarBrand) {
        brandBerry = document.createElement('span');
        brandBerry.className = 'gs-brand-berry';
        brandBerry.setAttribute('aria-hidden', 'true');
        brandBerry.append(createBerry('golden', { size: 15, tier: 'gold', phase: 5 }));
        sidebarBrand.append(brandBerry);
      }

      const loginBrand = document.querySelector('#login .brand-text strong');
      if (loginBrand) {
        loginBerry = document.createElement('span');
        loginBerry.className = 'gs-brand-berry gs-login-berry';
        loginBerry.setAttribute('aria-hidden', 'true');
        loginBerry.append(createBerry('golden', { size: 18, tier: 'gold', bob: true, phase: 0 }));
        loginBrand.append(loginBerry);
      }

      const header = document.querySelector('#shell > main > header');
      const connection = document.getElementById('connection');
      if (header) {
        headerHud = document.createElement('div');
        headerHud.className = 'gs-header-hud';
        motionButton = document.createElement('button');
        motionButton.type = 'button';
        motionButton.className = 'gs-motion-toggle';
        motionButton.addEventListener('click', () => {
          motionPaused = !motionPaused;
          syncMotionState();
        });
        headerHud.append(motionButton);
        header.insertBefore(headerHud, connection || null);
      }

      buildDashboardHero();
      observeConnection();
      observeStatusCards();

      reducedMotionQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
      onReducedMotionChange = () => syncSpriteLoop();
      reducedMotionQuery.addEventListener('change', onReducedMotionChange);

      onVisibilityChange = () => syncSpriteLoop();
      document.addEventListener('visibilitychange', onVisibilityChange);

      onDocumentClick = (event) => {
        const target = event.target?.closest?.('button.primary:not(:disabled), .button-link.primary');
        if (!target) return;
        const rect = target.getBoundingClientRect();
        const x = event.clientX > 0 ? event.clientX : rect.left + rect.width / 2;
        const y = event.clientY > 0 ? event.clientY : rect.top + rect.height / 2;
        spawnSparkles(x, y);
      };
      document.addEventListener('click', onDocumentClick);

      render(context);
    },
    update(context) {
      if (!mounted) return;
      render(context);
    },
    unmount,
  };
})();
