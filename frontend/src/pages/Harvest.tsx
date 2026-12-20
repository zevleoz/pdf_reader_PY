// A small engraved landscape for the Institute masthead.
function Wheat({ x, y, lean, scale }: { x: number; y: number; lean: number; scale: number }) {
  return <g transform={`translate(${x} ${y}) rotate(${lean}) scale(${scale})`} fill="#b4782a" stroke="#a46a29" strokeWidth=".65">
    <path d="M0 0Q-4 56 3 130 M-2 79Q-9 50 -30 38 Q-17 51 -2 82 M-2 69 Q3 40 22 26 Q10 42 -2 69" fill="#c08a40"/>
    {[0,1,2,3,4,5,6].map(n => <g key={n} transform={`translate(0 ${n*5})`}>
      <path d="M0 0 Q-6 0 -7 -10 Q-1 -6 0 0 M0 2 Q6 0 7 -9 Q1 -5 0 2"/>
      <path d="M-7 -10l-4 -14 M7 -9l6 -14" fill="none"/>
    </g>)}
    <path d="M0 0Q-4 -6 0 -15Q4 -6 0 0M0 -15v-13" />
  </g>;
}

export default function Harvest() {
  return <svg className="mt-harvest" aria-hidden="true" viewBox="0 0 810 166" preserveAspectRatio="xMaxYMax meet">
    <defs>
      <linearGradient id="mt-field"><stop stopColor="#fcfaf5" /><stop offset="1" stopColor="#f1d9a8" /></linearGradient>
      <linearGradient id="mt-fog"><stop stopColor="#fcfaf5"/><stop offset=".39" stopColor="#fcfaf5" stopOpacity="0"/></linearGradient>
    </defs>
    <circle cx="505" cy="87" r="49" fill="#f7ce83" />
    <path d="M0 133 Q143 97 255 118 T507 97 Q651 63 810 89 V166 H0" fill="#f5e8cb"/>
    <path d="M0 114 Q123 89 331 122 T810 94 V166H0" fill="url(#mt-field)"/>
    <g stroke="#af7534" fill="none" strokeWidth=".8">
      {[0,1,2,3,4,5,6,7,8,9,10,11].map(i => <path key={i} opacity=".6"
        d={`M0 ${112+i*5} Q120 ${80+i*6} 356 ${127+i*3} T810 ${98+i*6}`} />)}
      <path d="M0 170 Q180 138 349 141 C523 141 604 63 810 106V168" fill="url(#mt-field)"/>
      {Array.from({length:19},(_,i)=><path key={i} opacity=".56" d={`M${90+i*29} 170 Q${397+i*8} ${126+i} ${505+i*14} ${115-i*.7} T810 ${109+i*5}`} />)}
      <g fill="#be8b4b">
        {[322,336,389,398,420].map((x,i)=><path key={x} d={`M${x} 122 q-6 -9 0 -${[24,34,27,22,31][i]} q6 22 0 ${[24,34,27,22,31][i]}`} />)}
      </g>
      <path fill="#fff9ed" d="M347 121v-14l10-10 10 10v15zm20-14h17v15h-17z" />
      <path fill="#aa5637" d="M344 107l13-12h19l11 12h-20l-10-9-10 9zm11 14v-8h4v8zm17-6v-4h3v4z"/>
      <path strokeWidth="1.4" strokeLinecap="round" d="M341 54q6 -1 10 4q1 -6 8 -9m16-11q7 -1 10 4q2 -5 7 -7m13 23q4 -1 7 2q1 -4 7 -6"/>
    </g>
    <path d="M403 166 Q575 90 810 135V166" fill="#ebca88"/>
    <g stroke="#b37c34" fill="none" strokeWidth=".85">
      {Array.from({length:31},(_,i)=><path key={i} d={`M${408+i*14} 167 Q${534+i*9} ${108+i*2} 810 ${135+2*i}`} />)}
    </g>
    {[[575,107,-35,.72],[600,81,-19,.9],[639,49,-15,1.12],[680,84,11,.86],[716,41,9,1.21],[771,66,21,1.03],[749,104,-5,.8],[669,120,-25,.67],[808,92,-9,.94]].map(([x,y,lean,scale])=><Wheat key={x} {...{x,y,lean,scale}}/>)}
    <path fill="url(#mt-fog)" d="M0 0H810V166H0z"/>
  </svg>;
}
