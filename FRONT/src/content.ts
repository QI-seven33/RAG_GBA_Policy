// 首页内容模型。所有可编辑文案、城市信息、影像索引集中在此文件，
// 组件只负责组织排版与动效，不再硬编码文字。

export type Image = {
  base: string
  width: number
  alt: string
  position?: string
}

export type City = {
  key: string
  zh: string
  en: string
  /** 索引行右侧的一句话定位 */
  tag: string
  /** 首屏漂浮图阵的落点（视口百分比，中心点） */
  spot: { x: number; y: number; w: number; depth: number; rot: number }
  image: Image
}

export const cityImage = (base: string, width: number, alt: string, position = '50% 50%'): Image => ({ base, width, alt, position })

export const imgSrc = (image: Image) => `/explore-assets/${image.base}.webp`
export const imgSrcSet = (image: Image) =>
  `/explore-assets/${image.base}-640.webp 640w, /explore-assets/${image.base}-1200.webp 1200w, /explore-assets/${image.base}.webp ${image.width}w`

export const cities: City[] = [
  {
    key: 'hongkong', zh: '香港', en: 'Hong Kong', tag: '国际金融与专业服务',
    spot: { x: 82, y: 23, w: 130, depth: 0.85, rot: -3 },
    image: cityImage('hk-wide', 1920, '从太平山望向维多利亚港的香港夜景', '48% 50%'),
  },
  {
    key: 'macao', zh: '澳门', en: 'Macao', tag: '中葡平台与旅游休闲',
    spot: { x: 46, y: 92, w: 104, depth: 0.5, rot: 2 },
    image: cityImage('mo-wide', 1920, '晚霞与澳门半岛滨水天际线'),
  },
  {
    key: 'guangzhou', zh: '广州', en: 'Guangzhou', tag: '千年商都与华南腹地',
    spot: { x: 53, y: 12, w: 140, depth: 1, rot: 2.5 },
    image: cityImage('guangzhou', 1920, '广州珠江新城与河岸城市建筑', '50% 54%'),
  },
  {
    key: 'shenzhen', zh: '深圳', en: 'Shenzhen', tag: '创新与硬件供应链',
    spot: { x: 96, y: 44, w: 128, depth: 0.7, rot: -2 },
    image: cityImage('shenzhen', 1800, '深圳人才公园与深圳湾城市天际线'),
  },
  {
    key: 'zhuhai', zh: '珠海', en: 'Zhuhai', tag: '横琴合作区与海岛生活',
    spot: { x: 11, y: 22, w: 100, depth: 0.45, rot: -1.5 },
    image: cityImage('zhuhai-opera', 1920, '珠海大剧院日月贝与海岸线'),
  },
  {
    key: 'foshan', zh: '佛山', en: 'Foshan', tag: '家电、陶瓷与装备制造',
    spot: { x: 11, y: 76, w: 92, depth: 0.55, rot: 3 },
    image: cityImage('foshan', 1920, '佛山千灯湖公园与传统建筑'),
  },
  {
    key: 'huizhou', zh: '惠州', en: 'Huizhou', tag: '电子信息与山海空间',
    spot: { x: 4.5, y: 46, w: 88, depth: 0.45, rot: -2 },
    image: cityImage('huizhou', 1920, '惠州西湖湖面与画舫'),
  },
  {
    key: 'dongguan', zh: '东莞', en: 'Dongguan', tag: '供应链密度与智能制造',
    spot: { x: 64, y: 84, w: 108, depth: 0.75, rot: 1.5 },
    image: cityImage('dongguan', 1920, '东莞东江下游日落与河面'),
  },
  {
    key: 'zhongshan', zh: '中山', en: 'Zhongshan', tag: '深中通道与专业镇',
    spot: { x: 64, y: 10, w: 74, depth: 0.35, rot: -3 },
    image: cityImage('zhongshan', 1920, '中山岐江公园与城市建筑'),
  },
  {
    key: 'jiangmen', zh: '江门', en: 'Jiangmen', tag: '五邑侨乡与侨资网络',
    spot: { x: 33, y: 5, w: 84, depth: 0.55, rot: 1 },
    image: cityImage('jiangmen', 1920, '江门开平碉楼与乡野'),
  },
  {
    key: 'zhaoqing', zh: '肇庆', en: 'Zhaoqing', tag: '西江生态与湾区西缘',
    spot: { x: 86, y: 86, w: 112, depth: 0.65, rot: 2 },
    image: cityImage('zhaoqing', 1920, '肇庆七星岩与湖上亭台'),
  },
]

export type Act = {
  key: string
  no: string
  zh: string
  en: string
  pill: string
  /** 主叙事句，撑满一屏的那一句 */
  line: string[]
  lede: string
  tags: string[]
  coord: string
  image: Image
}

export const acts: Act[] = [
  {
    key: 'hongkong', no: '01', zh: '香港', en: 'Hong Kong', pill: '国际枢纽',
    line: ['一小时之外', '是另一套规则'],
    lede: '金融、航运与专业服务，把湾区接到世界。跨境通勤在同一个早晨里完成。',
    tags: ['高才通', '优秀人才入境', '专业服务'],
    coord: '22.32°N 114.17°E',
    image: cityImage('hk-wide', 1920, '维多利亚港夜景与港岛天际线', '48% 50%'),
  },
  {
    key: 'macao', no: '02', zh: '澳门', en: 'Macao', pill: '中葡平台',
    line: ['小城', '也有很长的半径'],
    lede: '旅游休闲、会展与中葡语系服务。步行半小时，穿过四种语言的街区。',
    tags: ['中葡平台', '会展文旅', '横琴合作'],
    coord: '22.20°N 113.54°E',
    image: cityImage('mo-wide', 1920, '澳门半岛滨水天际线与晚霞', '50% 52%'),
  },
  {
    key: 'guangzhou', no: '03', zh: '广州', en: 'Guangzhou', pill: '千年商都',
    line: ['两千年', '城门没有关过'],
    lede: '华南的教育、医疗与商贸腹地。枢纽把人流变成机会，也把机会摊得很平。',
    tags: ['应届落户', '创业补贴', '人才绿卡'],
    coord: '23.13°N 113.26°E',
    image: cityImage('guangzhou', 1920, '珠江新城与广州塔方向的城市界面', '50% 56%'),
  },
  {
    key: 'shenzhen', no: '04', zh: '深圳', en: 'Shenzhen', pill: '创新之城',
    line: ['四十年', '一座城的试验'],
    lede: '硬件供应链、创投资本与落户速度。试错成本最低的地方，也是最容易重新开始的地方。',
    tags: ['前海合作区', '孔雀计划', '人才住房'],
    coord: '22.54°N 114.06°E',
    image: cityImage('shenzhen', 1800, '深圳湾与后海天际线', '50% 50%'),
  },
]

export const concept = [
  { num: '一', word: '个湾区', note: '同一片水域，同一种生活节奏。' },
  { num: '两', word: '种制度', note: '规则不同，机会可以相通。' },
  { num: '三', word: '个关税区', note: '货物、资金与人，各有各的通道。' },
  { num: '十一', word: '座城市', note: '每一座，都值得单独了解一次。' },
]

export const tickerWords = cities.map(c => c.zh)

export const sampleQuestions = [
  '香港读完硕士去前海工作，有哪些补贴？',
  '高才通续签需要满足什么条件？',
  '广州应届硕士落户怎么办理？',
]

export const hero = {
  eyebrow: '粤港澳大湾区',
  eyebrowEn: 'THE GREATER BAY AREA',
  title: ['一湾', '十一城'],
  titleEn: 'One bay. Eleven cities.',
  deck: '从香港的规则，到深圳的速度；从广州的腹地，到澳门的半径。这里把十一座城市，连成一套可以生活、工作与重新开始的地方。',
  cue: '向下漫游',
  coord: '22.15°N — 114.15°E',
}

export const bridge: Image = cityImage('bridge', 1920, '港珠澳大桥珠海段', '50% 60%')
