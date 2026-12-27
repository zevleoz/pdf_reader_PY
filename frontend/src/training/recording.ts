// A fixed encoding lets the server verify actual sample duration on all browsers.
export async function toWave(source: Blob) {
  const rate = 16000;
  const audio = await new OfflineAudioContext(1, 1, rate).decodeAudioData(await source.arrayBuffer());
  if (audio.duration < 180) throw Error("音频实长不足 180 秒，请重录本题。");
  const size = audio.length * 2;
  const data = new DataView(new ArrayBuffer(44+size));
  function chars(pos:number, value:string) {
    for(let i=0;i<value.length;i++) data.setUint8(pos+i,value.charCodeAt(i));
  }
  chars(0,"RIFF"); data.setUint32(4,36+size,true); chars(8,"WAVEfmt ");
  data.setUint32(16,16,true); data.setUint16(20,1,true); data.setUint16(22,1,true);
  data.setUint32(24,rate,true); data.setUint32(28,rate*2,true);
  data.setUint16(32,2,true); data.setUint16(34,16,true);
  chars(36,"data"); data.setUint32(40,size,true);
  const channels = Array.from({length:audio.numberOfChannels},(_,i)=>audio.getChannelData(i));
  for(let n=0;n<audio.length;n++) {
    let v=0;
    for(const c of channels)v+=c[n];
    data.setInt16(44+2*n,Math.round(Math.max(-1,Math.min(1,v/channels.length))*32767),true);
  }
  return new Blob([data],{type:"audio/wav"});
}
