// GLSL for the intelligence core. All motion is computed on the GPU from a few uniforms.

// 3D simplex noise by Ian McEwan and Ashima Arts, MIT licence (github.com/ashima/webgl-noise).
const noise = /* glsl */ `
vec3 mod289(vec3 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 mod289(vec4 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 permute(vec4 x){return mod289(((x*34.0)+10.0)*x);}
vec4 taylorInvSqrt(vec4 r){return 1.79284291400159-0.85373472095314*r;}
float snoise(vec3 v){
  const vec2 C=vec2(1.0/6.0,1.0/3.0);
  const vec4 D=vec4(0.0,0.5,1.0,2.0);
  vec3 i=floor(v+dot(v,C.yyy));
  vec3 x0=v-i+dot(i,C.xxx);
  vec3 g=step(x0.yzx,x0.xyz);
  vec3 l=1.0-g;
  vec3 i1=min(g.xyz,l.zxy);
  vec3 i2=max(g.xyz,l.zxy);
  vec3 x1=x0-i1+C.xxx;
  vec3 x2=x0-i2+C.yyy;
  vec3 x3=x0-D.yyy;
  i=mod289(i);
  vec4 p=permute(permute(permute(i.z+vec4(0.0,i1.z,i2.z,1.0))+i.y+vec4(0.0,i1.y,i2.y,1.0))+i.x+vec4(0.0,i1.x,i2.x,1.0));
  float n_=0.142857142857;
  vec3 ns=n_*D.wyz-D.xzx;
  vec4 j=p-49.0*floor(p*ns.z*ns.z);
  vec4 x_=floor(j*ns.z);
  vec4 y_=floor(j-7.0*x_);
  vec4 x=x_*ns.x+ns.yyyy;
  vec4 y=y_*ns.x+ns.yyyy;
  vec4 h=1.0-abs(x)-abs(y);
  vec4 b0=vec4(x.xy,y.xy);
  vec4 b1=vec4(x.zw,y.zw);
  vec4 s0=floor(b0)*2.0+1.0;
  vec4 s1=floor(b1)*2.0+1.0;
  vec4 sh=-step(h,vec4(0.0));
  vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy;
  vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;
  vec3 p0=vec3(a0.xy,h.x);
  vec3 p1=vec3(a0.zw,h.y);
  vec3 p2=vec3(a1.xy,h.z);
  vec3 p3=vec3(a1.zw,h.w);
  vec4 norm=taylorInvSqrt(vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3)));
  p0*=norm.x;p1*=norm.y;p2*=norm.z;p3*=norm.w;
  vec4 m=max(0.5-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.0);
  m=m*m;
  return 105.0*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));
}`;

/** Translucent shell: noise deformation, fresnel rim and flowing contour filaments. */
export const shellVertex = /* glsl */ `
${noise}
uniform float uTime;
uniform float uAmp;
uniform float uPulse;
varying vec3 vNormal;
varying vec3 vView;
varying float vNoise;
void main(){
  vec3 p=position;
  float n=snoise(p*1.4+vec3(0.0,0.0,uTime*0.55));
  float n2=snoise(p*3.1-vec3(uTime*0.35));
  float d=(n*0.72+n2*0.28)*uAmp+uPulse;
  vNoise=n;
  vec4 mv=modelViewMatrix*vec4(p*(1.0+d),1.0);
  vNormal=normalize(normalMatrix*normal);
  vView=normalize(-mv.xyz);
  gl_Position=projectionMatrix*mv;
}`;

export const shellFragment = /* glsl */ `
uniform vec3 uA;
uniform vec3 uB;
uniform float uGlow;
varying vec3 vNormal;
varying vec3 vView;
varying float vNoise;
void main(){
  float rim=pow(1.0-max(dot(vNormal,vView),0.0),2.4);
  float line=1.0-smoothstep(0.0,0.035,abs(fract(vNoise*3.5)-0.5)-0.43);
  vec3 c=mix(uA,uB,smoothstep(-0.6,0.8,vNoise));
  float a=rim*uGlow*0.9+0.035+line*0.22*uGlow;
  gl_FragColor=vec4(c*(rim*1.3+0.12+line*0.7),a);
}`;

/** Energy filaments: noisy loops around the shell with a travelling highlight. */
export const filamentVertex = /* glsl */ `
${noise}
uniform float uTime;
uniform float uAmp;
attribute float aT;
attribute float aSeed;
varying float vAlpha;
void main(){
  vec3 p=position;
  float n=snoise(p*1.8+vec3(aSeed*7.0,uTime*0.4,aSeed));
  p*=1.0+n*(0.08+uAmp);
  float head=0.5+0.5*sin(aT*6.2831*2.0-uTime*2.4+aSeed*40.0);
  vAlpha=0.06+0.55*pow(head,6.0);
  gl_Position=projectionMatrix*modelViewMatrix*vec4(p,1.0);
}`;

export const lineFragment = /* glsl */ `
uniform vec3 uA;
uniform float uGlow;
varying float vAlpha;
void main(){ gl_FragColor=vec4(uA,vAlpha*uGlow); }`;

/** Orbital rings: a faint ellipse with a single comet-like highlight. */
export const ringVertex = /* glsl */ `
uniform float uTime;
attribute float aT;
varying float vAlpha;
void main(){
  float head=fract(aT-uTime*0.08);
  vAlpha=0.08+0.6*pow(head,10.0);
  gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.0);
}`;

/** Particles orbit on inclined planes. Positions come from attributes and time only. */
export const particleVertex = /* glsl */ `
uniform float uTime;
uniform float uPixel;
uniform float uSpread;
attribute float aRadius;
attribute float aAngle;
attribute float aIncl;
attribute float aNode;
attribute float aSpeed;
attribute float aSize;
varying float vAlpha;
varying float vMix;
void main(){
  float ang=aAngle+uTime*aSpeed;
  float r=aRadius*(1.0+uSpread*0.12*sin(uTime*0.7+aAngle*3.0));
  vec3 p=vec3(cos(ang)*r,0.0,sin(ang)*r);
  float ci=cos(aIncl),si=sin(aIncl);
  p=vec3(p.x,p.y*ci-p.z*si,p.y*si+p.z*ci);
  float cn=cos(aNode),sn=sin(aNode);
  p=vec3(p.x*cn+p.z*sn,p.y,-p.x*sn+p.z*cn);
  vec4 mv=modelViewMatrix*vec4(p,1.0);
  gl_PointSize=aSize*uPixel*(6.0/-mv.z);
  vAlpha=0.35+0.65*(0.5+0.5*sin(uTime*1.7+aAngle*11.0));
  vMix=fract(aAngle*0.159);
  gl_Position=projectionMatrix*mv;
}`;

export const particleFragment = /* glsl */ `
uniform vec3 uA;
uniform vec3 uB;
uniform float uGlow;
varying float vAlpha;
varying float vMix;
void main(){
  float d=length(gl_PointCoord-0.5);
  float a=smoothstep(0.5,0.0,d)*vAlpha*uGlow;
  if(a<0.01) discard;
  gl_FragColor=vec4(mix(uA,uB,vMix),a);
}`;
