"""東北東京間連系線：2027年度増強後の市場分断の試算。

使い方（numpy, scipy, holidays が必要）:
    python analysis/tohoku_tokyo_forecast.py path/to/occto_flow_tohoku_tokyo_30min.csv

入力: data/raw/spot_summary_*.csv（JEPX）と OCCTO 連系線潮流実績の30分値CSV。
手順: (1) 同じ月・時刻・平休日の中で運用容量が日ごとに変わったときの値差の変化を
トービットで推定（容量1GWあたりの値差の縮み幅 k）。(2) 直近1年の各コマで、運用容量を
OCCTO公表値の差だけ増やし、分断コマは「値差 − k×増加分 > 0」なら分断が残る、
非分断コマは「計画潮流 > 新しい容量」なら分断とみなす。
"""
# 東北→東京向き 運用容量（万kW）。OCCTO 2026_2_1（2026年6月9日）より。作業がない日の値。
# 値が【】だけの月は月の大半が作業時なので【】の値を通常値とする。
M=[4,5,6,7,8,9,10,11,12,1,2,3]
def T(*v): return dict(zip(M,v))
CAP={
 2026:{('wd','day'):T(355,355,245,525,525,525,525,555,555,620,536,290),
       ('wd','night'):T(345,345,275,555,555,521,521,545,535,540,486,325),
       ('hd','day'):T(355,355,245,525,525,525,455,555,555,620,620,470),
       ('hd','night'):T(345,345,275,555,555,521,406,545,535,540,540,446)},
 2027:{('wd','day'):T(525,480,480,525,525,525,481,555,735,700,730,530),
       ('wd','night'):T(466,466,411,555,531,501,406,511,725,720,750,525),
       ('hd','day'):T(525,480,480,525,525,525,481,555,735,700,730,560),
       ('hd','night'):T(471,471,411,555,531,511,406,511,725,720,750,555)},
}
# 作業時の最小運用容量（参考）
WORK2027={('wd','day'):T(525,480,480,525,None,None,426,546,595,None,625,545)}
LONG={2028:760,2029:760,2030:760,2031:820,2032:820,2033:820,2034:850,2035:850}
import csv,glob,datetime as dt,holidays,sys
JP=holidays.Japan(years=range(2025,2029))
def daytype(d):
    if d.weekday()>=5 or d in JP or (d.month==12 and d.day>=29) or (d.month==1 and d.day<=3): return 'hd'
    return 'wd'
def band(slot): return 'day' if 17<=slot<=44 else 'night'   # 昼間帯 8:00-22:00
def fy(d): return d.year if d.month>=4 else d.year-1
OCCTO_CSV=sys.argv[1] if len(sys.argv)>1 else 'data/raw/occto_flow_tohoku_tokyo_30min.csv'
def load():
    px={}
    for f in sorted(glob.glob('data/raw/spot_summary_202[5-6].csv')):
        for r in csv.DictReader(open(f,encoding='utf-8')):
            try: a=float(r['エリアプライス東北(円/kWh)']); b=float(r['エリアプライス東京(円/kWh)']); s=float(r['システムプライス(円/kWh)'])
            except: continue
            d=dt.datetime.strptime(r['受渡日'],'%Y/%m/%d').date()
            px[(d,int(r['時刻コード']))]=(a,b,s)
    out=[]
    for r in csv.DictReader(open(OCCTO_CSV,encoding='utf-8')):
        d=dt.date.fromisoformat(r['対象日付']); s=int(r['時刻コード'])
        if (d,s) not in px: continue
        a,b,sp=px[(d,s)]
        g=lambda k: float(r[k]) if r[k] else None
        out.append(dict(d=d,s=s,fy=fy(d),m=d.month,dt=daytype(d),bd=band(s),th=a,tk=b,sys=sp,split=(b-a>0.005),rsplit=(a-b>0.005),
            cap=g('運用容量(順方向)_平均'),mg=g('マージン(順方向)_平均'),adj=g('広域調整枠(順方向)_平均'),free=g('空容量(順方向)_平均'),
            plan=g('計画潮流(順方向)_平均'),flow=g('潮流実績_平均'),ext=g('運用容量拡大分(順方向)_平均')))
    return out

import numpy as np, collections, json
from scipy.optimize import minimize
from scipy.special import log_ndtr
from scipy.stats import norm
def tobit(rows):
    keys={}; idx=[]
    for r in rows: idx.append(keys.setdefault((r['d'].year,r['d'].month,(r['s']-1)//2,r['dt']),len(keys)))
    idx=np.array(idx); K=len(keys)
    C=np.array([(r['cap']-r['mg'])/1000 for r in rows]); y=np.array([r['tk']-r['th'] for r in rows]); cen=~np.array([r['split'] for r in rows])
    y=np.where(cen,0,y)
    def f(p):
        a=p[:K]; k=p[K]; ls=p[K+1]; s=np.exp(ls)
        mu=a[idx]-k*C; z=(y-mu)/s
        ll=np.where(cen, log_ndtr(-z), -0.5*z*z-0.9189385-ls)
        # gradients
        lam=np.exp(norm.logpdf(-z)-log_ndtr(-z))  # for censored: d/dmu log Phi(-z)= -lam/s
        dmu=np.where(cen,-lam/s, z/s)
        dls=np.where(cen, lam*z, z*z-1)
        g=np.zeros_like(p); np.add.at(g,idx,dmu); g[K]=-(dmu*C).sum(); g[K+1]=dls.sum()
        return -ll.sum(), -g
    p0=np.zeros(K+2); 
    for kk,i in keys.items(): pass
    p0[:K]=1.0; p0[K]=1.0; p0[K+1]=np.log(3)
    r=minimize(f,p0,jac=True,method='L-BFGS-B',options=dict(maxiter=5000))
    return r.x[K], np.exp(r.x[K+1]), r.success, len(rows), K
R=load()
import numpy as np, collections, datetime as dt, json
base=[r for r in R if dt.date(2026,1,1)<=r['d']<=dt.date(2026,12,19)]
def clean(rows):
    g=collections.defaultdict(list)
    for r in rows: g[(r['d'].year,r['d'].month,(r['s']-1)//2,r['dt'])].append(r)
    return [x for v in g.values() if 0<sum(y['split'] for y in v)<len(v) for x in v]
K={b:tobit(clean([r for r in R if r['d'].year==2026 and r['bd']==b]))[0] for b in ('day','night')}
print('k (yen/kWh per GW):',{b:round(v,2) for b,v in K.items()})
import statistics as st
_g=collections.defaultdict(list)
for r in base: _g[(r['m'],r['dt'],r['bd'])].append(r['cap'])
MED={k:st.median(v) for k,v in _g.items()}
def ref(r):
    if r['m']>=4: return CAP[2026][(r['dt'],r['bd'])][r['m']]*10
    return MED[(r['m'],r['dt'],r['bd'])]
def capnew(r,scen):
    if scen=='fy2027': return CAP[2027][(r['dt'],r['bd'])][r['m']]*10
    if scen=='fy2026tbl': return CAP[2026][(r['dt'],r['bd'])][r['m']]*10
    return scen  # flat MW
def run(scen,kmul=1.0,grow=0.0,lin=False):
    out=collections.defaultdict(lambda:[0,0.0,0.0,0.0,0])  # n, split_base, split_new, spread_base_sum, spread_new_sum
    for r in base:
        C0=r['cap']-r['mg']; C1=C0+capnew(r,scen)-ref(r); dC=(C1-C0)/1000
        k=K[r['bd']]*kmul
        sp=r['tk']-r['th'] if r['split'] else 0.0
        if r['split']:
            lat=sp+k*grow/1000-k*dC
            new=lat>0; nsp=max(0,lat)
        else:
            new=(r['plan']+grow)>C1+1e-6; nsp=0.0  # spread unknown, small
        o=out[r['m']]; o[0]+=1; o[1]+=r['split']; o[2]+=new; o[3]+=sp; o[4]+=nsp
    return out
def table(out):
    rows=[]
    for m in [4,5,6,7,8,9,10,11,12,1,2,3]:
        n,a,b,sa,sb=out[m]; rows.append((m,a/n,b/n,sa/n,sb/n))
    tot=[sum(out[m][i] for m in out) for i in range(5)]
    return rows,(tot[1]/tot[0],tot[2]/tot[0],tot[3]/tot[0],tot[4]/tot[0])
res={}
for name,args in [('FY2027 公表運用容量',dict(scen='fy2027')),('FY2027 需要側+50万kW',dict(scen='fy2027',grow=500)),
                  ('FY2027 k×0.5（解消しにくい）',dict(scen='fy2027',kmul=0.5)),('FY2027 k×2（解消しやすい）',dict(scen='fy2027',kmul=2)),
                  ('増強後通年 7,000MW',dict(scen=7000)),('増強後通年 7,600MW',dict(scen=7600)),('増強後通年 7,600MW 需要側+100万kW',dict(scen=7600,grow=1000))]:
    rows,tot=table(run(**args)); res[name]=dict(rows=rows,tot=tot)
    print(f"{name}: 分断率 {tot[0]*100:.0f}% → {tot[1]*100:.0f}%  平均値差(全コマ) {tot[2]:.2f} → {tot[3]:.2f}")
    print('   ',' '.join(f"{m}月 {a*100:.0f}→{b*100:.0f}" for m,a,b,_,_ in rows))


def hourly(scen,grow=0):
    h=collections.defaultdict(lambda:[0,0,0])
    for r in base:
        C0=r['cap']-r['mg']; C1=C0+capnew(r,scen)-ref(r); dC=(C1-C0)/1000; k=K[r['bd']]
        if r['split']: new=(r['tk']-r['th'])+k*grow/1000-k*dC>0
        else: new=r['plan']+grow>C1+1e-6
        x=h[(r['s']-1)//2]; x[0]+=1; x[1]+=r['split']; x[2]+=new
    return [(k,v[1]/v[0],v[2]/v[0]) for k,v in sorted(h.items())]
H={'fy2027':hourly('fy2027'),'7600':hourly(7600),'7000':hourly(7000)}
for i in range(24): print(i, *(f"{H[k][i][1]*100:.0f}/{H[k][i][2]*100:.0f}" for k in H))

# share of split slots by spread bucket, base
sp=[r['tk']-r['th'] for r in base if r['split']]
print('spread pct', [round(float(np.percentile(sp,p)),1) for p in (10,25,50,75,90)], 'n',len(sp))
mid=[r for r in base if r['split'] and r['bd']=='day']
print('day split with Tohoku<=0.1:',round(100*np.mean([r['th']<=0.1 for r in mid])))
# ---- 2028年度以降の見通しと東京・東北の価格への影響 ----
# 値差の縮みを東京と東北に分ける割合（同じ月・時刻の中での容量の変化に対する価格の変化から推定：昼 0.47/(0.47+1.63)、夜はほぼ東京側）

SH={'day':0.22,'night':0.9}
def run2(scen,grow=0.0):
    n=0; sp_n=0; tk0=tk1=th0=th1=0.0; dn=dd=0; tkd0=tkd1=0.0; spread1=0.0
    for r in base:
        C0=r['cap']-r['mg']; C1=C0+capnew(r,scen)-ref(r); dC=(C1-C0)/1000; k=K[r['bd']]; s=SH[r['bd']]
        tk,th=r['tk'],r['th']
        if r['split']:
            sp=tk-th; lat=sp+k*grow/1000-k*dC; new=max(0,lat); d=new-sp
        else:
            ex=(r['plan']+grow-C1)/1000; new=max(0,k*ex); d=new
        # spread change d: Tokyo moves by s*d, Tohoku by -(1-s)*d
        ntk=tk+s*d; nth=th-(1-s)*d
        n+=1; sp_n+=new>0; tk0+=tk; tk1+=ntk; th0+=th; th1+=nth; spread1+=new
        if r['bd']=='day': dd+=1; tkd0+=tk; tkd1+=ntk
    return dict(split=sp_n/n, tk0=tk0/n, tk1=tk1/n, th0=th0/n, th1=th1/n, tkd0=tkd0/dd, tkd1=tkd1/dd, spread=spread1/n)
capby={2027:'fy2027',2028:7600,2029:7600,2030:7600,2031:8200,2032:8200,2033:8200,2034:8500,2035:8500}
out={}
for g in (0,500):
    for y,c in capby.items():
        r=run2(c,grow=g*(y-2026)); out[(g,y)]=r
        print(g,y,f"split {r['split']*100:.0f}% Tokyo {r['tk0']:.2f}->{r['tk1']:.2f} ({r['tk1']-r['tk0']:+.2f}) Tohoku {r['th0']:.2f}->{r['th1']:.2f} ({r['th1']-r['th0']:+.2f}) TokyoDay {r['tkd1']-r['tkd0']:+.2f} spread {r['spread']:.2f}")

print('---')
def bands(scen,grow=0):
    acc=collections.defaultdict(lambda:[0,0.0,0.0,0.0,0.0])
    for r in base:
        C0=r['cap']-r['mg']; C1=C0+capnew(r,scen)-ref(r); dC=(C1-C0)/1000; k=K[r['bd']]; s=SH[r['bd']]
        if r['split']:
            sp=r['tk']-r['th']; new=max(0,sp+k*grow/1000-k*dC); d=new-sp
        else: d=max(0,k*(r['plan']+grow-C1)/1000)
        a=acc[r['bd']]; a[0]+=1; a[1]+=r['tk']; a[2]+=s*d; a[3]+=r['th']; a[4]+=-(1-s)*d
    for b,a in acc.items(): print(scen,grow,b,f"Tokyo {a[1]/a[0]:.2f} {a[2]/a[0]:+.2f} ({100*a[2]/a[1]:+.1f}%) Tohoku {a[3]/a[0]:.2f} {a[4]/a[0]:+.2f}")
bands(7600); bands(8500)
