const sky=document.querySelector('#sky')
let seed=25
const rand=()=> (seed=seed*16807%2147483647)/2147483647
function pine(x,y,h,c='#103e3a',snow='#adc6bb'){
 let s='<path fill="'+c+'" d="M-3 0h6v-50h-6z"/>'
 for(let i=0;i<7;i++){
  let w=7+i*2.5,t=-100+i*10
  for(let sign of [1,-1]){
   let b= t+22+rand()*4
   s+='<g transform="scale('+sign+' 1)"><path fill="'+c+'" d="M-1 '+t+' Q'+w*.55+' '+(b-6)+' '+w+' '+b+'l-6 -1 2 3 -9 -4 1 3 L-1 '+b+'Z"/><path fill="'+snow+'" d="M0 '+t+'Q'+w*.55+' '+(b-6)+' '+w+' '+b+'l-6 -1 1 2 -8 -5 1 3 L0 '+(b-10)+'Z"/></g>'
  }
 }
 return '<g transform="translate('+x+' '+y+') scale('+h/100+')">'+s+'</g>'
}
function hall(x,y,k,clock){
 let s='<path fill="#244643" d="M0 0v-93h244V0z"/><path fill="#153334" d="M-6 -93l23 -34h210l23 34Z"/><path fill="#e5e9d9" d="M-7 -94l23 -36h212l23 36 -39 -3 -35 4 -42 -5 -72 4 -24 -3Z"/>'
 function windowPane(x,y){
 return '<g transform="translate('+x+' '+y+')"><path fill="'+(rand()<.24?'#527470':'#ffd58a')+'" d="M0 0v-17q5 -10 10 0V0Z"/><path stroke="#4a5041" d="M5 0v-21M0 -13h10"/><path stroke="#e2e1cb" stroke-width="2" d="M-2 1h14"/></g>'
 }
 for(let i=0;i<10;i++)for(let j=0;j<2;j++)s+=windowPane(9+24*i,-16-41*j)
 if(clock)s+='<path fill="#2a4943" d="M96 0v-174h52V0Z"/><path fill="#143737" d="M91 -174l31 -70 31 70Z"/><path fill="#e5eddc" d="M91 -174l31 -70 -10 48 4 -2 -8 24ZM91 -174h62v5H91zM92 -117h60v4H92Z"/><path stroke="#edc68a" stroke-width="2" d="M122 -238v-20"/><circle cx="122" cy="-258" r="3" fill="#ffdc88"/><circle cx="122" cy="-143" r="17" fill="#ffd48c" stroke="#132e31" stroke-width="4"/><path fill="none" stroke="#334441" stroke-width="2" d="M113 -149l9 6 8 -10"/>'
 s+='<path fill="#385651" d="M77 0v-90l45 -35 45 35V0z"/><path fill="none" stroke="#f2efdb" stroke-width="6" d="M70 -87l52 -41 52 41"/><path fill="#ffcc7e" d="M111 0v-30a11 11 0 0 1 22 0V0Z"/>'
 for(let i=0;i<3;i++)s+=windowPane(96+i*21,-58)
 return '<g transform="translate('+x+' '+y+') scale('+k+')">'+s+'</g>'
}
function draw(){
 const w=innerWidth,h=innerHeight, k=Math.min(h/820,w/610), W=w/k
 seed=25
 let s='<defs><radialGradient id="glow"><stop stop-color="#ffcc70" stop-opacity=".58"/><stop offset="1" stop-color="#ffa63c" stop-opacity="0"/></radialGradient></defs>'
 for(let i=0;i<150;i++){
 let x=rand()*w,y=rand()*h
 s+='<circle cx="'+x+'" cy="'+y+'" r="'+(.25+rand()*1.05)+'" fill="#fff4ce" opacity="'+(.25+rand()*.65)+'"/>'
 }
 for(let i=0;i<16;i++){
 let x=(i%2?1:-1)*(.23+rand()*.25)*w+w/2,y=rand()*h*.74
 s+='<path transform="translate('+x+' '+y+') scale('+(.3+rand()*.68)+')" fill="#fbd490" d="M0 -12Q1 -1 7 0Q1 1 0 12Q-1 1 -7 0Q-1 -1 0 -12"/>'
 }
 s+='<g transform="translate(0 '+h+') scale('+k+')">'
 for(let i=0;i<W;i+=17)s+=pine(i,-72,50+rand()*98,'#39625c','#658982')
 s+=hall(-42,-71,.9,true)+hall(W-214,-76,1,false)
 if(W>950)s+=hall(169,-73,.63,false)+hall(W-372,-74,.68,true)
 for(let i=0;i<22;i++)s+=pine((i%2?W:0)+(i%2?-1:1)*rand()*Math.min(W*.47,420),-49-rand()*27,40+rand()*95)
 s+='<path fill="#c5d8d1" d="M0 -110 Q'+W*.5+' -45 '+W+' -108V0H0Z"/><path fill="#eceddf" d="M0 -92 Q'+W*.6+' -27 '+W+' -88 V0H0Z"/><path fill="#a6c0bc" d="M'+W*.5+' -75q85 15 21 29t42 46h-135q-19 -26 50 -43t22 -32"/>'
 for(let sign of [1,-1]){
 let x=sign==1?0:W
 s+=pine(x+sign*113,-27,148)+pine(x+sign*14,-17,sign==1?223:307,'#0a3432','#dce5db')+pine(x+sign*62,5,116)
 for(let j=0;j<3;j++){
 let p=W/2+sign*(60+j*53),y=-68+j*24
 s+='<g transform="translate('+p+' '+y+') scale('+(0.52+j*.31)+')"><path stroke="#153733" stroke-width="4" d="M0 0v-58"/><circle cy="-65" r="43" fill="url(#glow)"/><path fill="#ffe3a3" stroke="#26413a" stroke-width="2" d="M-5 -56l-3 -17h16l-3 17Z"/><path fill="#203836" d="M-11 -73l11 -9 11 9Z"/></g>'
 }
 }
 sky.setAttribute('viewBox','0 0 '+w+' '+h);sky.innerHTML=s+'</g>'
}
draw();addEventListener('resize',draw)
for(let i=0;i<52;i++){
 let dot=document.createElement('i')
 dot.style.cssText='left:'+rand()*100+'%;width:'+(1+rand()*3)+'px;animation-duration:'+(9+rand()*15)+'s;animation-delay:-'+rand()*24+'s'
 document.querySelector('#snow').append(dot)
}
