// The skyline and reflections share a horizon so they stay aligned on rotation.
const sky = document.querySelector('#sky')
let seed = 27
const random = () => (seed = seed * 16807 % 2147483647) / 2147483647
function firework(x, y, radius, color, delay) {
  let rays = ''
  const n = 55
  for (let i=0; i<n; i++) {
    const theta = 2*Math.PI*(i+random()*.45)/n
    const len = radius * (.67 + random()*.33) * (i%3 ? 1 : .62)
    const dx = Math.cos(theta)*len, dy = Math.sin(theta)*len
    const bend = .18*len
    const arc = t => [dx*t,dy*t+bend*t*t].join(' ')
    rays += '<path d="M'+arc(.15)+' Q'+dx*.575+' '+(dy*.575+bend*.15)+' '+arc(1)+'" stroke-width="'+(.45+random()*.7)+'" stroke-dasharray="'+(1+random()*4)+' '+(1+random()*3)+'" opacity="'+(.4+random()*.55)+'"/>'
    rays += '<circle cx="'+dx+'" cy="'+(dy+bend)+'" r="'+(.5+random()*1.1)+'" stroke="none" fill="'+color+'"/>'
  }
  return '<g transform="translate('+x+' '+y+')"><g class="burst" style="animation-delay:'+delay+'s" fill="none" stroke="'+color+'" stroke-linecap="round">'+rays+'</g></g>'
}
function campus(x,scale,tower){
  let panes=''
  for(let col=0;col<12;col++) for(let row=0;row<3;row++) {
    const tint=random()<.28?'#44577a':random()<.55?'#ffdda2':'#cd8c64'
    panes+='<path transform="translate('+(10+col*15)+' '+(-8-row*16)+')" fill="'+tint+'" d="M0 0v-8q3 -5 6 0v8h-2.6v-7h-.9v7Z"/>'
  }
  const spire=tower?`<path fill="#10203e" d="M77 -63v-62h36v62Z M74 -125l21 -49 21 49Z"/>
  <path stroke="#ffcf8f" fill="none" d="M95 -183v10l-20 48h40M76 -91h38M81 -86v17M109 -86v17"/>
  <circle cx="95" cy="-108" r="11" fill="#ffdb98" stroke="#885545" stroke-width="2"/>
  <path d="M95 -117v9l-1 -6" fill="none" stroke="#17254a" stroke-width="1.5"/>`:''
  return `<g transform="translate(${x} 0) scale(${scale})">
  <path fill="#192c50" d="M0 0v-56h190V0Z"/><path fill="#0e1e3d" d="M-5 -56l15 -16h170l15 16Z"/>
  <path stroke="#ca8a66" d="M-4 -56h198M10 -72h170"/>${panes}${spire}
  <path fill="#101c38" d="M63 0v-54l32 -23 32 23V0Z"/>
  <path fill="none" stroke="#edb778" stroke-width="1.6" d="M60 -53l35 -25 35 25H60M68 -5h54"/>
  <path fill="#edba7e" d="M86 0v-28a9 9 0 0 1 18 0V0Z"/>
  <path stroke="#ac8065" stroke-width="2" d="M72 -49v44M79 -49v44M111 -49v44M118 -49v44"/>
  </g>`
}
function draw(){
  seed=2027
  const w=innerWidth,h=innerHeight,k=Math.min(h/800,w/570),W=w/k
  let s='<defs><linearGradient id="lake" x2="0" y2="1"><stop stop-color="#53577b"/><stop offset="1" stop-color="#081731"/></linearGradient></defs>'
  for(let i=0;i<195;i++){
    const x=random()*w,y=random()*h*.83
    s+='<circle cx="'+x+'" cy="'+y+'" r="'+(.2+random())+'" fill="#ffe6bc" opacity="'+(.22+random()*.6)+'"/>'
  }
  for(let i=0;i<17;i++){
    const x=w*(i%2 ? .02+random()*.145:.835+random()*.145)
    s+='<path transform="translate('+x+' '+(random()*h*.74)+') scale('+(.28+random()*.42)+')" fill="#ffda94" d="M0 -12Q1 -1 7 0Q1 1 0 12Q-1 1 -7 0Q-1 -1 0 -12"/>'
  }
  const small=w/h<.9
  const r=Math.min(w*.206,h*.19)
  s+=firework(w*(small ? .025:.18),h*(small ? .365:.31),r,'#fbd093',-1.4)
  s+=firework(w*(small ? .92:.84),h*.165,r*.78,'#ffe2aa',-3)
  s+=firework(w*(small ? .94:.74),h*(small ? .735:.695),r*.61,'#ffb898',-2)
  if(!small)s+=firework(w*.24,h*.62,r*.42,'#e7b0a1',-4)
  s+='<g transform="translate(0 '+(h-63*k)+') scale('+k+')">'
  let lights=''
  for(let x=0;x<W;x+=12+random()*17){
    const height=14+random()*46
    s+='<rect x="'+x+'" y="-'+height+'" width="33" height="'+height+'" fill="#354364"/>'
  }
  for(let x=0;x<W;x+=112)s+=campus(x,.62,false)
  s+=campus(-28,.94,true)+campus(W-154,1.03,false)
  if(W>950)s+=campus(W-290,.86,true)+campus(146,.87,false)
  s+='<rect width="'+W+'" height="64" fill="url(#lake)"/>'
  for(let x=0;x<W;x+=27){
    lights+='<circle cx="'+x+'" cy="-3" r="1.9" fill="#ffdd9a"/>'
    for(let j=0;j<13;j++){
      const depth=random()**2
      lights+='<path stroke="'+(j%3?'#e9ad72':'#8b9cc5')+'" opacity="'+(.7-depth*.6)+'" d="M'+(x-4+(random()-.5)*(5+depth*21))+' '+(depth*58)+'h'+(1+random()*13)+'"/>'
    }
  }
  sky.setAttribute('viewBox','0 0 '+w+' '+h)
  sky.innerHTML=s+lights+'</g>'
}
draw()
addEventListener('resize',draw)
