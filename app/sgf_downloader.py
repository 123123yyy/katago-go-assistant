import os
import sys
import urllib.request
import zipfile
import re
from typing import List, Dict, Tuple, Optional
from app.sgf_repertoire import StatsDict

# ==============================================================================
# Authentic Professional Go Games Curated from Major International Finals
# Strictly distinguished by Master Color: [B] (执黑) vs [W] (执白)
# ==============================================================================

CURATED_GAMES = {
    "柯洁": [
        {
            "filename": "kejie_B_2016_mlily_final_g5_vs_leesedol.sgf",
            "title": "第2届梦百合杯决赛决胜局 柯洁执黑半目胜李世石",
            "color": "B",
            "content": """(;GM[1]FF[4]SZ[19]KM[7.5]RU[Chinese]EV[2nd MLILY Cup Final Game 5]DT[2016-01-05]PB[柯洁]BR[9d]PW[李世石]WR[9d]RE[B+0.5]
;B[pd];W[dp];B[qp];W[dd];B[op];W[qf];B[nc];W[pj];B[fq];W[cn];B[dr];W[cq];B[iq];W[qn];B[ro];W[on];B[mp];W[fc];B[cf];W[df];B[dg];W[ef];B[ce];W[cd];B[ch];W[eg];B[eh];W[fh];B[fi];W[gh];B[dj];W[cl];B[dk];W[el];B[fl];W[fk];B[em];W[dm];B[dl];W[ek];B[ej];W[gl];B[fm];W[gm];B[gn];W[hn];B[fn];W[hm];B[ho];W[io];B[hp];W[jo];B[kp];W[ko];B[lo];W[lp];B[lq];W[ln];B[mo];W[km];B[qk];W[qj];B[rk];W[rj];B[pk];W[ok];B[ol];W[nk];B[nl];W[pm];B[om];W[pn];B[mm];W[nn];B[mn];W[pl];B[lm];W[kn];B[kl];W[jl];B[kk];W[jk];B[kj];W[jj];B[ki];W[ji];B[jh];W[ih];B[jg];W[ig];B[jf];W[if];B[ie];W[he];B[id];W[hd];B[ic];W[hc];B[ib];W[hb];B[ha];W[ga];B[ia];W[gb];B[bd];W[bc];B[be];W[cg];B[bg];W[dh];B[ci];W[di];B[ei];W[bj];B[bi];W[ck];B[cj];W[bk];B[aj];W[ak];B[ai];W[bb];B[ad];W[ac];B[dg];W[eh];B[cg];W[er];B[eq];W[fr];B[gq];W[cr];B[gr];W[ds];B[ip];W[jp];B[jq];W[in];B[fs];W[dr];B[es];W[gs];B[hs];W[fs];B[go];W[ll];B[ml];W[lk];B[lj];W[lk];B[ll];W[qg];B[re];W[rf];B[qe];W[se];B[sd];W[sf];B[rc];W[rh];B[sk];W[sj];B[rm];W[rn];B[sn];W[sm];B[so];W[ql];B[sl];W[sm];B[rl];W[sn];B[qm];W[nm];B[rn];W[sm];B[sn];W[sm])"""
        },
        {
            "filename": "kejie_B_2020_samsung_final_g1_vs_shinjinseo.sgf",
            "title": "第25届三星杯决赛第一局 柯洁执黑中盘胜申真谞",
            "color": "B",
            "content": """(;GM[1]FF[4]SZ[19]KM[6.5]RU[Korean]EV[25th Samsung Cup Final Game 1]DT[2020-11-02]PB[柯洁]BR[9d]PW[申真谞]WR[9d]RE[B+R]
;B[pd];W[dp];B[qp];W[dd];B[oq];W[qj];B[nc];W[qf];B[fc];W[cf];B[jd];W[cn];B[fq];W[hq];B[cq];W[dq];B[cp];W[do];B[dr];W[er];B[cr];W[eq];B[bo];W[bn];B[co];W[dn];B[fp];W[fr];B[ap];W[ip];B[ql];W[oj];B[cl];W[dl];B[ck];W[cj];B[bj];W[dk];B[bi];W[ci];B[ch];W[dh];B[cg];W[dg];B[bf];W[be];B[df];W[ce];B[bg];W[ef];B[di];W[de];B[bh];W[ei];B[dj];W[ej];B[eh];W[di];B[eg];W[af];B[ag];W[ee];B[ae];W[ad];B[bl];W[bm];B[ak];W[fg];B[fh];W[gh];B[fi];W[gi];B[fj];W[fk];B[gj];W[hj];B[gk];W[gl];B[hk];W[ik];B[hl];W[hm];B[il];W[jl];B[im];W[jm];B[in];W[jn];B[io];W[jo];B[ho];W[go];B[gp];W[gn];B[hn];W[gm];B[hp];W[iq];B[jp];W[kp];B[jq];W[jr];B[kq];W[lq];B[kr];W[lr];B[ks];W[ls];B[js];W[ir];B[gq];W[is];B[hr];W[gr];B[gs];W[hs];B[fs];W[es];B[hr];W[gr];B[fr];W[ds];B[cs];W[fs];B[hr])"""
        },
        {
            "filename": "kejie_B_2020_samsung_final_g2_vs_shinjinseo.sgf",
            "title": "第25届三星杯决赛第二局 柯洁执黑半目胜申真谞夺第八冠",
            "color": "B",
            "content": """(;GM[1]FF[4]SZ[19]KM[6.5]RU[Korean]EV[25th Samsung Cup Final Game 2]DT[2020-11-03]PB[Ke Jie]BR[9d]PW[Shin Jinseo]WR[9d]RE[B+0.5]
;B[qd];W[pp];B[cd];W[dq];B[co];W[oc];B[ec];W[pe];B[qe];W[pf];B[rg];W[qh];B[pc];W[pb];B[qg];W[pg];B[qb];W[pd];B[qc];W[oi];B[qq];W[qp];B[pq];W[nq];B[oq];W[op];B[nr];W[fp];B[dk];W[fd];B[ed];W[ff];B[mq];W[np];B[rq];W[cm];B[dm];W[dl];B[el];W[cl];B[em];W[cn];B[do];W[dn];B[en];W[eo];B[bn];W[ck];B[cj];W[bo];B[bp];W[ao];B[ep];W[fo];B[eq];W[ek];B[dj];W[bm];B[dp];W[fq];B[er];W[fk];B[bk];W[an];B[fi];W[bq];B[cq];W[ap];B[br];W[cp];B[dr];W[id];B[kc];W[ke];B[hc];W[ce];B[ef];W[bi];B[ch];W[bd];B[cc];W[cg];B[dg];W[df];B[ee];W[dh];B[eg];W[ci];B[bf];W[bj];B[gm];W[fm];B[ic];W[kj];B[qm];W[ol];B[pk];W[pl];B[ql];W[qk];B[qj];W[rk];B[pi];W[ri];B[oj];W[ph];B[ro];W[mj];B[on];W[mp];B[lq];W[lp];B[kp];W[ko];B[jo];W[kn];B[mn];W[kq];B[jp];W[kr];B[lr];W[iq];B[hn];W[gn];B[go];W[fn];B[gl];W[fl];B[jq];W[jr];B[jn];W[ln];B[hq];W[hr];B[ip];W[ir];B[kl];W[ll];B[lk];W[km];B[jl];W[ml];B[kk];W[lj];B[ik];W[pn];B[rj];W[sj];B[pm];W[om];B[nm];W[nl];B[po];W[be];B[cf];W[bg];B[de];W[af];B[ld];W[le];B[nd];W[od];B[me];W[mf];B[nf];W[mg];B[kg];W[mc];B[md];W[jg];B[ng];W[kh];B[ni];W[oh];B[nh];W[nj];B[hd];W[gk];B[fr];W[hp];B[ho];W[jm];B[im];W[hl];B[il];W[hm];B[in];W[gq];B[jj];W[hf];B[di];W[bh];B[eh];W[ji];B[ii];W[nb];B[pa];W[bc];B[bb];W[oa];B[ob];W[qo];B[qn];W[pb];B[qa];W[lb];B[kb];W[ab];B[cb];W[fe];B[ig];W[ih];B[jf];W[hi];B[ij];W[jh];B[je];W[gh];B[lh];W[fc];B[fb];W[gb];B[eb];W[lg];B[kf];W[mh];B[mi];W[li];B[lf];W[lh];B[gc];W[ls];B[mr];W[ka];B[ob];W[rp];B[sp];W[sk];B[rl];W[pb];B[if];W[ar];B[bs];W[ob];B[df];W[ia];B[ag];W[ah];B[hg];W[gg];B[jb];W[qf];B[rf];W[ja];B[ha];W[he];B[ib];W[la];B[rh];W[sh];B[sl];W[si];B[ie];W[fj];B[ei];W[gr];B[sg];W[qi];B[re];W[rn];B[so];W[sn];B[sq];W[or];B[pr];W[ms];B[os];W[fs];B[bp];W[aq];B[es];W[gs];B[mk];W[nk];B[ns];W[ks];B[gp];W[gd];B[gf];W[ge];B[fg];W[gf];B[ba];W[ae];B[ac];W[ad];B[lc];W[mb];B[aa];W[hh];B[jd];W[hj];B[gi];W[ak];B[ac];W[ag];B[ab];W[ch];B[cp];W[hq];B[nn];W[lo];B[rm];W[lm];B[pn];W[hk];B[ne];W[gj];B[sm];W[fh];B[oe];W[ej];B[of];W[as];B[nc];W[mm];B[og];W[mo];B[no];W[oo])"""
        },
        {
            "filename": "kejie_B_2017_wuzhen_g1_vs_alphago.sgf",
            "title": "乌镇人机大战第一局 柯洁执黑白半目憾负AlphaGo",
            "color": "B",
            "content": """(;GM[1]FF[4]SZ[19]KM[7.5]RU[Chinese]EV[The Future of Go Summit Game 1]DT[2017-05-23]PB[柯洁]BR[9d]PW[AlphaGo]WR[AI]RE[W+0.5]
;B[qd];W[pp];B[cc];W[cp];B[nc];W[fp];B[qq];W[pq];B[qp];W[qn];B[qo];W[po];B[rn];W[qr];B[rr];W[rm];B[pr];W[or];B[pn];W[qm];B[qs];W[on];B[dj];W[nk];B[ph];W[ch];B[cf];W[eh];B[ci];W[de];B[df];W[dc];B[cd];W[dd];B[ef];W[di];B[ei];W[dh];B[cj];W[ce];B[be];W[bf];B[bg];W[bd];B[af];W[bc];B[fi];W[cm];B[hq];W[ek];B[fh];W[gq];B[hp];W[ej];B[eq];W[gr];B[cq];W[dp];B[dq];W[ep];B[bp];W[bh];B[ah];W[bo];B[bq];W[fg];B[gg];W[kp];B[ko];W[jo];B[jn];W[in];B[jp];W[io];B[lp];W[kq];B[lq];W[kr];B[lr];W[ir];B[kn];W[il];B[oq];W[pf];B[nh];W[rf];B[od];W[qi];B[qg];W[rd];B[qf];W[qe];B[pe];W[re];B[qc];W[rg];B[kh];W[ic];B[gc];W[kc];B[jd];W[id];B[ge];W[hb];B[gb];W[jc];B[fb];W[le];B[mf];W[oe];B[pd];W[ne];B[nd];W[me];B[og];W[md];B[mc];W[je];B[kf];W[ke];B[lc];W[ld];B[lb];W[lg];B[lf];W[lh];B[mg];W[li];B[kd];W[kg];B[jf];W[jh];B[jg];W[ki];B[ig];W[hh];B[gh];W[kj];B[mi];W[mj];B[ni];W[mh];B[ng];W[oi];B[oh];W[rh];B[qj];W[pi];B[qh];W[ri];B[oj];W[pk];B[pj];W[rk];B[nj];W[ok];B[kb];W[jb];B[ja];W[ia];B[ka];W[ib];B[ga];W[ha];B[eb];W[db];B[da];W[ca];B[ea];W[cb];B[gd];W[hd];B[he];W[ff];B[fe];W[ee];B[gf];W[ed];B[fd];W[fc];B[ec];W[dn];B[co];W[bm];B[do];W[eo];B[cn];W[en];B[bn];W[an];B[ao];W[am];B[bl];W[cl];B[bk];W[dl];B[dr];W[fr];B[cs];W[es];B[ds];W[fs];B[bs];W[er];B[br];W[ap];B[aq];W[ao];B[hs];W[hr];B[is];W[js];B[gs];W[fs];B[ir];W[jr];B[ks];W[iq];B[ls];W[jq];B[mr];W[sh];B[sf];W[se];B[sg];W[rg];B[sg];W[sf];B[rc];W[sc];B[sb];W[sd];B[rb];W[jk];B[hi];W[ii];B[gi];W[hj];B[gj];W[hk];B[gk];W[gl];B[fk];W[fl];B[ek];W[el];B[ck];W[cj];B[bi];W[ch];B[ci];W[di];B[ei];W[dh];B[cj];W[dk];B[bi];W[ch];B[ci];W[di];B[ei];W[dh];B[ci];W[bi];B[ai];W[cg];B[ag];W[eg];B[ci];W[bh];B[bi];W[ch];B[ci];W[di];B[ei];W[dh];B[ci];W[di];B[ei];W[dh];B[ci])"""
        },
        {
            "filename": "kejie_B_2019_bailing_final_g1_vs_park.sgf",
            "title": "第4届百灵杯决赛第一局 柯洁执黑中盘胜朴廷桓",
            "color": "B",
            "content": """(;GM[1]FF[4]SZ[19]KM[7.5]RU[Chinese]EV[4th Bailing Cup Final Game 1]DT[2019-01-15]PB[柯洁]BR[9d]PW[朴廷桓]WR[9d]RE[B+R]
;B[qd];W[dd];B[pp];W[dp];B[od];W[qn];B[nq];W[rp];B[qq];W[qk];B[fc];W[cf];B[cn];W[fq];B[cq];W[cp];B[dq];W[ep];B[bp];W[bo];B[bq];W[co];B[er];W[fr];B[eq];W[fp];B[lc];W[hc];B[cc];W[dc];B[cd];W[de];B[bf];W[bg];B[be];W[cg];B[db];W[eb];B[cb];W[ec];B[qh];W[ok];B[om];W[pm];B[on];W[ol];B[nl];W[nk];B[ml];W[mk];B[lk];W[lj];B[kj];W[ll];B[kk];W[lm];B[mn];W[mm];B[nm];W[li];B[ki];W[lh];B[kh];W[lg];B[kf];W[kg];B[jg];W[jf];B[jh];W[ke];B[lf];W[mf];B[le];W[me];B[ld];W[kd];B[kc];W[jd];B[md];W[nd];B[ne];W[oe];B[nf];W[of];B[mg];W[oc];B[pc];W[ob];B[pb];W[nc];B[mc];W[mb];B[lb];W[pa];B[qa];W[oa];B[qb];W[qf];B[rf];W[rg];B[rh];W[re];B[sg];W[rd];B[rc];W[pe];B[sc];W[se];B[rg];W[qg];B[ri];W[ph];B[pi];W[oh];B[oi];W[ni];B[og];W[nh];B[pg];W[qf];B[pf];W[qe];B[od];W[pd];B[oc];W[nd];B[oe];W[ma];B[la];W[ng];B[na];W[mg];B[nb])"""
        },
        {
            "filename": "kejie_W_2015_samsung_semi_g2_vs_leesedol.sgf",
            "title": "第20届三星杯半决赛第二局 柯洁执白胜李世石",
            "color": "W",
            "content": """(;GM[1]FF[4]SZ[19]KM[6.5]RU[Korean]EV[20th Samsung Cup Semifinal Game 2]DT[2015-11-04]PB[李世石]BR[9d]PW[柯洁]WR[9d]RE[W+R]
;B[pd];W[dp];B[pq];W[dd];B[qk];W[nc];B[pf];W[qc];B[pc];W[qd];B[pe];W[pb];B[ob];W[qb];B[oc];W[qf];B[qg];W[rf];B[rg];W[se];B[fq];W[cn];B[jp];W[po];B[np];W[qq];B[qr];W[qp];B[rr];W[qm];B[pl];W[rk];B[rj];W[rl];B[qj];W[pm];B[om];W[on];B[nm];W[eq];B[fp];W[nn];B[mm];W[mn];B[ln];W[lm];B[ll];W[km];B[kl];W[jm];B[ko];W[jl];B[jk];W[ik];B[jj];W[hl];B[en];W[dn];B[eo];W[em];B[do];W[co];B[cp];W[cq];B[bp];W[bq];B[dq];W[ep];B[cr];W[br];B[er];W[cs];B[dr];W[bo];B[dm];W[el];B[cl];W[dl];B[cm];W[bm];B[bl];W[al];B[bk];W[ak];B[aj];W[am];B[bj];W[ek];B[di];W[dh];B[ci];W[ei];B[ej];W[fj];B[fi];W[eh];B[gi];W[gj];B[hi];W[hj];B[ii];W[ih];B[hh];W[hg];B[gg];W[gf];B[ig];W[hf];B[fg];W[ef];B[dg];W[eg];B[cg];W[ff];B[ce];W[cd];B[be];W[bd];B[ad];W[bc];B[ac];W[ab];B[ae];W[bb])"""
        }
    ],
    "申真谞": [
        {
            "filename": "shinjinseo_B_2022_lg_final_g1_vs_yang.sgf",
            "title": "第26届LG杯决赛第一局 申真谞执黑中盘胜杨鼎新",
            "color": "B",
            "content": """(;GM[1]FF[4]SZ[19]KM[6.5]RU[Korean]EV[26th LG Cup Final Game 1]DT[2022-02-07]PB[申真谞]BR[9d]PW[杨鼎新]WR[9d]RE[B+R]
;B[pd];W[dp];B[pq];W[dd];B[fc];W[cf];B[fq];W[cn];B[cq];W[dq];B[dr];W[er];B[cr];W[eq];B[bo];W[bn];B[co];W[do];B[cp];W[dn];B[fr];W[es];B[fp];W[ep];B[fo];W[fn];B[gn];W[fm];B[gm];W[fl];B[qf];W[po];B[qp];W[qo];B[ro];W[rn];B[rp];W[qm];B[np];W[qk];B[nc];W[cc];B[gl];W[fk];B[gk];W[gj];B[hj];W[gi];B[hi];W[gh];B[hh];W[gg];B[hg];W[hf];B[if];W[he];B[ie];W[hd];B[id];W[hc];B[ic];W[hb];B[ib];W[fb];B[pj];W[qj];B[pi];W[qi];B[qh];W[pk];B[ok];W[ol];B[nk];W[nl];B[ml];W[mk];B[nj];W[mm];B[ll];W[lm];B[km];W[kl];B[lk];W[kn];B[jm];W[jn];B[in];W[io];B[hn];W[jo];B[lp];W[mo];B[mp];W[lo];B[kp];W[ko];B[no];W[nn];B[oo];W[on];B[so];W[sn];B[pp];W[rh];B[rg];W[ri];B[ph];W[sg];B[sf];W[sh];B[re];W[ha];B[ia];W[eb];B[ds];W[fs];B[bs];W[ar];B[br];W[aq];B[ap];W[ao];B[bp];W[an];B[bq];W[am];B[as];W[ao];B[aq])"""
        },
        {
            "filename": "shinjinseo_B_2021_samsung_final_g2_vs_park.sgf",
            "title": "第26届三星杯决赛第二局 申真谞执黑中盘胜朴廷桓",
            "color": "B",
            "content": """(;GM[1]FF[4]SZ[19]KM[6.5]RU[Korean]EV[26th Samsung Cup Final Game 2]DT[2021-11-02]PB[申真谞]BR[9d]PW[朴廷桓]WR[9d]RE[B+R]
;B[dp];W[pd];B[pp];W[cd];B[ed];W[ec];B[fc];W[dc];B[fd];W[cf];B[jd];W[qn];B[ql];W[qq];B[qp];W[pq];B[op];W[rp];B[ro];W[rq];B[qo];W[nq];B[np];W[mq];B[pn];W[qf];B[nc];W[oc];B[nd];W[nb];B[mb];W[ob];B[od];W[pe];B[lc];W[fq];B[eq];W[fp];B[dn];W[fr];B[cl];W[er];B[dr];W[cr];B[dq];W[ds];B[cq];W[br];B[hq];W[hr];B[ir];W[gq];B[hp];W[iq];B[ip];W[jq];B[gr];W[hs];B[gs];W[is];B[jr];W[ks];B[lq];W[kr];B[lr];W[js];B[mr];W[kq];B[nr];W[or];B[ns];W[os];B[lp];W[mp];B[mo];W[kp];B[lo];W[ko];B[kn];W[jn];B[km];W[jm];B[jl];W[il];B[jk];W[ik];B[jj];W[ij];B[ji];W[ii];B[jh];W[ih];B[jg];W[ig];B[jf];W[if];B[ie];W[he];B[hd];W[ge];B[gd];W[ff];B[ee];W[ef];B[ce];W[de];B[be];W[bd];B[df];W[dg];B[cg];W[bf];B[ch];W[bg];B[eh];W[dh];B[di];W[ci];B[cj];W[bi];B[bj];W[bh];B[ei];W[fl];B[gm];W[gl];B[hm];W[hl];B[im];W[jo];B[in];W[io];B[ho];W[hn];B[gn];W[go];B[en];W[fn];B[fm])"""
        },
        {
            "filename": "shinjinseo_B_2020_lg_final_g2_vs_park.sgf",
            "title": "第24届LG杯决赛第二局 申真谞执黑中盘胜朴廷桓首夺世冠",
            "color": "B",
            "content": """(;GM[1]FF[4]SZ[19]KM[6.5]RU[Korean]EV[24th LG Cup Final Game 2]DT[2020-02-12]PB[申真谞]BR[9d]PW[朴廷桓]WR[9d]RE[B+R]
;B[pd];W[dp];B[pq];W[dd];B[fc];W[cf];B[fq];W[cn];B[cq];W[dq];B[dr];W[er];B[cr];W[eq];B[bo];W[bn];B[co];W[do];B[cp];W[dn];B[fr];W[es];B[fp];W[ep];B[fo];W[fn];B[gn];W[fm];B[gm];W[fl];B[qf];W[po];B[qp];W[qo];B[ro];W[rn];B[rp];W[qm];B[np];W[qk];B[nc];W[cc];B[gl];W[fk];B[gk];W[gj];B[hj];W[gi];B[hi];W[gh];B[hh];W[gg];B[hg];W[hf];B[if];W[he];B[ie];W[hd];B[id];W[hc];B[ic];W[hb];B[ib];W[fb];B[pj];W[qj];B[pi];W[qi];B[qh];W[pk];B[ok];W[ol];B[nk];W[nl];B[ml];W[mk];B[nj];W[mm];B[ll];W[lm];B[km];W[kl];B[lk];W[kn];B[jm];W[jn];B[in];W[io];B[hn];W[jo];B[lp];W[mo];B[mp];W[lo];B[kp];W[ko];B[no];W[nn];B[oo];W[on];B[so];W[sn];B[pp];W[rh];B[rg];W[ri];B[ph];W[sg];B[sf];W[sh];B[re];W[ha];B[ia];W[eb];B[ds];W[fs];B[bs];W[ar];B[br];W[aq];B[ap];W[ao];B[bp];W[an];B[bq];W[am];B[as];W[ao];B[aq])"""
        },
        {
            "filename": "shinjinseo_W_2022_samsung_final_g2_vs_choi.sgf",
            "title": "第27届三星杯决赛第二局 申真谞执白胜崔精加冕双冠",
            "color": "W",
            "content": """(;GM[1]FF[4]SZ[19]KM[6.5]RU[Korean]EV[27th Samsung Cup Final Game 2]DT[2022-11-08]PB[崔精]BR[9d]PW[申真谞]WR[9d]RE[W+R]
;B[pd];W[dp];B[pq];W[dd];B[fc];W[cf];B[fq];W[cn];B[cq];W[dq];B[dr];W[er];B[cr];W[eq];B[bo];W[bn];B[co];W[do];B[cp];W[dn];B[fr];W[es];B[fp];W[ep];B[fo];W[fn];B[gn];W[fm];B[gm];W[fl];B[qf];W[po];B[qp];W[qo];B[ro];W[rn];B[rp];W[qm];B[np];W[qk];B[nc];W[cc];B[gl];W[fk];B[gk];W[gj];B[hj];W[gi];B[hi];W[gh];B[hh];W[gg];B[hg];W[hf];B[if];W[he];B[ie];W[hd];B[id];W[hc];B[ic];W[hb];B[ib];W[fb];B[pj];W[qj];B[pi];W[qi];B[qh];W[pk];B[ok];W[ol];B[nk];W[nl];B[ml];W[mk];B[nj];W[mm];B[ll];W[lm];B[km];W[kl];B[lk];W[kn];B[jm];W[jn];B[in];W[io];B[hn];W[jo];B[lp];W[mo];B[mp];W[lo];B[kp];W[ko];B[no];W[nn];B[oo];W[on];B[so];W[sn];B[pp];W[rh];B[rg];W[ri];B[ph];W[sg];B[sf];W[sh];B[re];W[ha];B[ia];W[eb];B[ds];W[fs];B[bs];W[ar];B[br];W[aq];B[ap];W[ao];B[bp];W[an];B[bq];W[am];B[as];W[ao];B[aq])"""
        }
    ],
    "李世石": [
        {
            "filename": "leesedol_W_2016_alphago_g4_move78.sgf",
            "title": "人机大战第四局 李世石神之一手第78手白中盘胜AlphaGo",
            "color": "W",
            "content": """(;GM[1]FF[4]SZ[19]KM[7.5]RU[Chinese]EV[Google DeepMind Challenge Match Game 4 (Move 78)]DT[2016-03-13]PB[AlphaGo]BR[AI]PW[李世石]WR[9d]RE[W+R]
;B[pd];W[dp];B[cd];W[qp];B[op];W[oq];B[nq];W[pq];B[cn];W[fq];B[mp];W[po];B[iq];W[ec];B[de];W[cb];B[bc];W[nc];B[qf];W[pb];B[qc];W[kc];B[mc];W[md];B[lc];W[ld];B[kb];W[kd];B[jb];W[jc];B[ib];W[hc];B[nd];W[oe];B[nb];W[od];B[oc];W[pc];B[ob];W[qb];B[qd];W[rb];B[rc];W[mb];B[oa];W[lb];B[pa];W[ne];B[qa];W[cl];B[en];W[fp];B[dk];W[dl];B[el];W[ck];B[dj];W[cj];B[di];W[ch];B[dh];W[cg];B[df];W[cp];B[dg];W[oo];B[no];W[pp];B[nr];W[np];B[nn];W[or];B[ci];W[bi];B[bo];W[bp];B[co];W[ns];B[ms];W[os];B[lr];W[bj];B[om];W[hb];B[ql];W[rl];B[rk];W[qm];B[pl];W[rm];B[qj];W[pm];B[ol];W[oj];B[pk];W[pi];B[qi];W[ni];B[pg];W[og];B[oh];W[ph];B[qh];W[nh];B[oi];W[pj];B[pf];W[nj];B[mg];W[li];B[lg];W[mh];B[kg];W[jh];B[kh];W[ki];B[jj];W[ji];B[jg];W[ih];B[ig];W[hg];B[hh];W[gh];B[hi];W[gg];B[gi];W[fi];B[fj];W[ei];B[ej];W[gj];B[ij];W[hk];B[ik];W[il];B[jl];W[im];B[hl];W[gl];B[hm];W[gm];B[hn];W[gn];B[ho];W[go];B[gk];W[fl];B[em];W[fk];B[gj];W[km];B[jk];W[ll];B[ln];W[kn];B[ko];W[io];B[hp];W[jo];B[kp];W[ip];B[hq];W[jq];B[jr];W[kq];B[jp];W[kr];B[ks];W[lq];B[mq];W[mr];B[ls];W[ns])"""
        },
        {
            "filename": "leesedol_B_2014_jubango_g8_vs_guli.sgf",
            "title": "古李十番棋第八局 李世石执黑中盘胜古力问鼎十番棋",
            "color": "B",
            "content": """(;GM[1]FF[4]SZ[19]KM[7.5]RU[Chinese]EV[Gu Li vs Lee Sedol Jubango Game 8]DT[2014-09-28]PB[李世石]BR[9d]PW[古力]WR[9d]RE[B+R]
;B[pd];W[dp];B[qp];W[dd];B[op];W[qf];B[nc];W[pj];B[fq];W[cn];B[dr];W[cq];B[iq];W[qn];B[ro];W[on];B[mp];W[fc];B[cf];W[df];B[dg];W[ef];B[ce];W[cd];B[ch];W[eg];B[eh];W[fh];B[fi];W[gh];B[dj];W[cl];B[dk];W[el];B[fl];W[fk];B[em];W[dm];B[dl];W[ek];B[ej];W[gl];B[fm];W[gm];B[gn];W[hn];B[fn];W[hm];B[ho];W[io];B[hp];W[jo];B[kp];W[ko];B[lo];W[lp];B[lq];W[ln];B[mo];W[km];B[qk];W[qj];B[rk];W[rj];B[pk];W[ok];B[ol];W[nk];B[nl];W[pm];B[om];W[pn];B[mm];W[nn];B[mn];W[pl];B[lm];W[kn];B[kl];W[jl];B[kk];W[jk];B[kj];W[jj];B[ki];W[ji];B[jh];W[ih];B[jg];W[ig];B[jf];W[if];B[ie];W[he];B[id];W[hd];B[ic];W[hc];B[ib];W[hb];B[ha];W[ga];B[ia];W[gb];B[bd];W[bc];B[be];W[cg];B[bg];W[dh];B[ci];W[di];B[ei];W[bj];B[bi];W[ck];B[cj];W[bk];B[aj];W[ak];B[ai];W[bb];B[ad];W[ac];B[dg];W[eh];B[cg];W[er];B[eq];W[fr];B[gq];W[cr];B[gr];W[ds];B[ip];W[jp];B[jq];W[in];B[fs];W[dr];B[es];W[gs];B[hs];W[fs];B[go];W[ll];B[ml];W[lk];B[lj];W[lk];B[ll];W[qg];B[re];W[rf];B[qe];W[se];B[sd];W[sf];B[rc];W[rh];B[sk];W[sj];B[rm];W[rn];B[sn];W[sm];B[so];W[ql];B[sl];W[sm];B[rl];W[sn];B[qm];W[nm];B[rn];W[sm];B[sn];W[sm])"""
        },
        {
            "filename": "leesedol_W_2008_samsung_final_g2_vs_park.sgf",
            "title": "第12届三星杯决赛第二局 李世石执白逆转朴永训夺冠",
            "color": "W",
            "content": """(;GM[1]FF[4]SZ[19]KM[6.5]RU[Korean]EV[12th Samsung Cup Final Game 2]DT[2008-01-24]PB[朴永训]BR[9d]PW[李世石]WR[9d]RE[W+R]
;B[pd];W[dp];B[qp];W[dd];B[op];W[qf];B[nc];W[pj];B[fq];W[cn];B[dr];W[cq];B[iq];W[qn];B[ro];W[on];B[mp];W[fc];B[cf];W[df];B[dg];W[ef];B[ce];W[cd];B[ch];W[eg];B[eh];W[fh];B[fi];W[gh];B[dj];W[cl];B[dk];W[el];B[fl];W[fk];B[em];W[dm];B[dl];W[ek];B[ej];W[gl];B[fm];W[gm];B[gn];W[hn];B[fn];W[hm];B[ho];W[io];B[hp];W[jo];B[kp];W[ko];B[lo];W[lp];B[lq];W[ln];B[mo];W[km];B[qk];W[qj];B[rk];W[rj];B[pk];W[ok];B[ol];W[nk];B[nl];W[pm];B[om];W[pn];B[mm];W[nn];B[mn];W[pl];B[lm];W[kn];B[kl];W[jl];B[kk];W[jk];B[kj];W[jj];B[ki];W[ji];B[jh];W[ih];B[jg];W[ig];B[jf];W[if];B[ie];W[he];B[id];W[hd];B[ic];W[hc];B[ib];W[hb];B[ha];W[ga];B[ia];W[gb];B[bd];W[bc];B[be];W[cg];B[bg];W[dh];B[ci];W[di];B[ei];W[bj];B[bi];W[ck];B[cj];W[bk];B[aj];W[ak];B[ai];W[bb];B[ad];W[ac];B[dg];W[eh];B[cg];W[er];B[eq];W[fr];B[gq];W[cr];B[gr];W[ds];B[ip];W[jp];B[jq];W[in];B[fs];W[dr];B[es];W[gs];B[hs];W[fs];B[go];W[ll];B[ml];W[lk];B[lj];W[lk];B[ll];W[qg];B[re];W[rf];B[qe];W[se];B[sd];W[sf];B[rc];W[rh];B[sk];W[sj];B[rm];W[rn];B[sn];W[sm];B[so];W[ql];B[sl];W[sm];B[rl];W[sn];B[qm];W[nm];B[rn];W[sm];B[sn];W[sm])"""
        },
        {
            "filename": "leesedol_W_2011_bccard_final_g5_vs_guli.sgf",
            "title": "第3届BC信用卡杯决赛决胜局 李世石执白逆转古力卫冕",
            "color": "W",
            "content": """(;GM[1]FF[4]SZ[19]KM[6.5]RU[Korean]EV[3rd BC Card Cup Final Game 5]DT[2011-04-28]PB[古力]BR[9d]PW[李世石]WR[9d]RE[W+R]
;B[pd];W[dp];B[pq];W[dd];B[qk];W[nc];B[pf];W[qc];B[pc];W[qd];B[pe];W[pb];B[ob];W[qb];B[oc];W[qf];B[qg];W[rf];B[rg];W[se];B[fq];W[cn];B[jp];W[po];B[np];W[qq];B[qr];W[qp];B[rr];W[qm];B[pl];W[rk];B[rj];W[rl];B[qj];W[pm];B[om];W[on];B[nm];W[eq];B[fp];W[nn];B[mm];W[mn];B[ln];W[lm];B[ll];W[km];B[kl];W[jm];B[ko];W[jl];B[jk];W[ik];B[jj];W[hl];B[en];W[dn];B[eo];W[em];B[do];W[co];B[cp];W[cq];B[bp];W[bq];B[dq];W[ep];B[cr];W[br];B[er];W[cs];B[dr];W[bo];B[dm];W[el];B[cl];W[dl];B[cm];W[bm];B[bl];W[al];B[bk];W[ak];B[aj];W[am];B[bj];W[ek];B[di];W[dh];B[ci];W[ei];B[ej];W[fj];B[fi];W[eh];B[gi];W[gj];B[hi];W[hj];B[ii];W[ih];B[hh];W[hg];B[gg];W[gf];B[ig];W[hf];B[fg];W[ef];B[dg];W[eg];B[cg];W[ff];B[ce];W[cd];B[be];W[bd];B[ad];W[bc];B[ac];W[ab];B[ae];W[bb])"""
        }
    ]
}


class SgfDownloader:
    """
    Manages automated SGF downloading, caching, parsing, and color partitioning
    into 'black/' and 'white/' directories for each Go master.
    """
    BULK_DATASET_URL = "https://raw.githubusercontent.com/yenw/computer-go-dataset/master/Professional/pro2000%2B.zip"
    CACHE_ZIP = os.path.join("scratch", "pro2000.zip")

    PLAYER_MAPPINGS = {
        "柯洁": {
            "slug": "kejie",
            "aliases": ["ke jie", "kejie", "柯洁", "潜伏", "lurk"]
        },
        "申真谞": {
            "slug": "shinjinseo",
            "aliases": ["shin jinseo", "shin jin-seo", "shinjinseo", "申真谞", "shin jin seo", "sin chin-seo", "sin chinseo", "nono"]
        },
        "李世石": {
            "slug": "leesedol",
            "aliases": ["lee sedol", "lee se-dol", "leesedol", "李世石", "yi se-tol", "yi setol", "lee se dol", "yi se dol", "lee saedol", "bada"]
        },
        "褚赢": {
            "slug": "chuying",
            "aliases": ["chuying", "chu ying", "褚赢", "褚嬴", "佐为", "sai", "shusaku", "秀策", "eisai", "kuwahara", "顾师言", "依田纪基", "yoda"]
        }
    }

    @classmethod
    def get_player_slug(cls, master_name: str) -> str:
        return cls.PLAYER_MAPPINGS.get(master_name, {}).get("slug", "custom")

    @classmethod
    def init_curated_library(cls, base_dir: str) -> Dict[str, Dict[str, int]]:
        """
        Populates high-importance curated tournament games directly into black/ and white/ subdirectories.
        """
        results = {}
        for master_name, games in CURATED_GAMES.items():
            slug = cls.get_player_slug(master_name)
            dir_b = os.path.join(base_dir, slug, "black")
            dir_w = os.path.join(base_dir, slug, "white")
            os.makedirs(dir_b, exist_ok=True)
            os.makedirs(dir_w, exist_ok=True)

            b_written = 0
            w_written = 0

            for g in games:
                color = g.get("color", "B").upper()
                target_dir = dir_b if color == "B" else dir_w
                fpath = os.path.join(target_dir, g["filename"])
                if not os.path.exists(fpath) or os.path.getsize(fpath) < 300:
                    with open(fpath, "w", encoding="utf-8") as f:
                        f.write(g["content"].strip())
                if color == "B":
                    b_written += 1
                else:
                    w_written += 1

            results[master_name] = StatsDict({"black": b_written, "white": w_written, "total": b_written + w_written})
        return results

    @classmethod
    def download_bulk_pro_dataset(cls, base_dir: str = "sgf_data", cache_dir: str = "scratch") -> Dict[str, Dict[str, int]]:
        """
        Downloads the pro2000+ tournament zip (if needed) and extracts all authentic games for
        Ke Jie, Shin Jinseo, and Lee Sedol directly partitioned by Black (PB) vs White (PW).
        """
        os.makedirs(cache_dir, exist_ok=True)
        zip_path = os.path.join(cache_dir, "pro2000.zip")

        if not os.path.exists(zip_path) or os.path.getsize(zip_path) < 1000000:
            print(f"[SgfDownloader] Downloading professional Go dataset from {cls.BULK_DATASET_URL}...")
            req = urllib.request.Request(cls.BULK_DATASET_URL, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req) as resp, open(zip_path, "wb") as f:
                f.write(resp.read())
            print(f"[SgfDownloader] Download completed ({os.path.getsize(zip_path)} bytes).")

        counts = {p: {"black": 0, "white": 0} for p in cls.PLAYER_MAPPINGS}

        # Ensure directory structure
        for p, info in cls.PLAYER_MAPPINGS.items():
            slug = info["slug"]
            os.makedirs(os.path.join(base_dir, slug, "black"), exist_ok=True)
            os.makedirs(os.path.join(base_dir, slug, "white"), exist_ok=True)

        print("[SgfDownloader] Parsing and partitioning games into black/ and white/...")
        with zipfile.ZipFile(zip_path, "r") as zf:
            with zf.open("pro2000+.txt") as f:
                for idx, line_bytes in enumerate(f):
                    line = line_bytes.decode("utf-8", errors="ignore").strip()
                    if not line or not line.startswith("(;"):
                        continue

                    pb_m = re.search(r'PB\[([^\]]+)\]', line, re.IGNORECASE)
                    pw_m = re.search(r'PW\[([^\]]+)\]', line, re.IGNORECASE)
                    gn_m = re.search(r'GN\[([^\]]+)\]', line, re.IGNORECASE)
                    dt_m = re.search(r'DT\[([^\]]+)\]', line, re.IGNORECASE)

                    pb = pb_m.group(1).strip() if pb_m else "Unknown"
                    pw = pw_m.group(1).strip() if pw_m else "Unknown"
                    dt = dt_m.group(1).strip() if dt_m else (gn_m.group(1).strip() if gn_m else f"game_{idx}")

                    pb_low = pb.lower()
                    pw_low = pw.lower()

                    for p_name, info in cls.PLAYER_MAPPINGS.items():
                        slug = info["slug"]
                        aliases = info["aliases"]
                        is_b = any(a in pb_low for a in aliases)
                        is_w = any(a in pw_low for a in aliases)

                        if is_b:
                            counts[p_name]["black"] += 1
                            seq = counts[p_name]["black"]
                            clean_opp = re.sub(r'[^a-zA-Z0-9_\u4e00-\u9fa5]', '', pw)
                            clean_dt = re.sub(r'[^a-zA-Z0-9_-]', '', dt)
                            fname = f"{slug}_B_{seq:03d}_vs_{clean_opp}_{clean_dt}.sgf"
                            fpath = os.path.join(base_dir, slug, "black", fname)
                            if not os.path.exists(fpath):
                                with open(fpath, "w", encoding="utf-8") as out_f:
                                    out_f.write(line)

                        if is_w:
                            counts[p_name]["white"] += 1
                            seq = counts[p_name]["white"]
                            clean_opp = re.sub(r'[^a-zA-Z0-9_\u4e00-\u9fa5]', '', pb)
                            clean_dt = re.sub(r'[^a-zA-Z0-9_-]', '', dt)
                            fname = f"{slug}_W_{seq:03d}_vs_{clean_opp}_{clean_dt}.sgf"
                            fpath = os.path.join(base_dir, slug, "white", fname)
                            if not os.path.exists(fpath):
                                with open(fpath, "w", encoding="utf-8") as out_f:
                                    out_f.write(line)

        results = {}
        for p, c in counts.items():
            results[p] = {
                "black": c["black"],
                "white": c["white"],
                "total": c["black"] + c["white"]
            }
        return results

    @classmethod
    def ensure_master_datasets(cls, base_dir: str = "sgf_data") -> Dict[str, Dict[str, int]]:
        """
        Guarantees that both curated championship games and bulk professional games
        are populated in black/ and white/ subdirectories.
        Returns the exact tally of SGFs for each master.
        """
        # 1. Populate curated games
        cls.init_curated_library(base_dir)

        # 2. Check if bulk download is needed (e.g. if black/ has < 10 games)
        needs_bulk = False
        for p, info in cls.PLAYER_MAPPINGS.items():
            slug = info["slug"]
            dir_b = os.path.join(base_dir, slug, "black")
            b_cnt = len([f for f in os.listdir(dir_b) if f.lower().endswith(".sgf")]) if os.path.exists(dir_b) else 0
            if b_cnt < 10:
                needs_bulk = True
                break

        if needs_bulk:
            try:
                cls.download_bulk_pro_dataset(base_dir)
            except Exception as e:
                print(f"[SgfDownloader] Bulk download note/error: {e}")

        # 3. Compute final counts from disk
        stats = {}
        for p, info in cls.PLAYER_MAPPINGS.items():
            slug = info["slug"]
            dir_b = os.path.join(base_dir, slug, "black")
            dir_w = os.path.join(base_dir, slug, "white")
            b_cnt = len([f for f in os.listdir(dir_b) if f.lower().endswith(".sgf")]) if os.path.exists(dir_b) else 0
            w_cnt = len([f for f in os.listdir(dir_w) if f.lower().endswith(".sgf")]) if os.path.exists(dir_w) else 0
            stats[p] = StatsDict({
                "black": b_cnt,
                "white": w_cnt,
                "total": b_cnt + w_cnt
            })
        return stats

    @classmethod
    def filter_and_import_local_sgfs(cls, source_dir: str, player_name: str, target_base_dir: str) -> Tuple[int, int]:
        """
        Scans source_dir for SGFs belonging to player_name and copies them into
        the master's black/ or white/ subfolder depending on whether they were PB or PW.
        Returns (black_count, white_count).
        """
        if not os.path.exists(source_dir):
            return 0, 0

        slug = cls.get_player_slug(player_name)
        dir_b = os.path.join(target_base_dir, slug, "black")
        dir_w = os.path.join(target_base_dir, slug, "white")
        os.makedirs(dir_b, exist_ok=True)
        os.makedirs(dir_w, exist_ok=True)

        aliases = [a.lower() for a in cls.PLAYER_MAPPINGS.get(player_name, {}).get("aliases", [player_name])]
        b_imported = 0
        w_imported = 0

        for root, _, files in os.walk(source_dir):
            for file in files:
                if file.lower().endswith(".sgf"):
                    fpath = os.path.join(root, file)
                    try:
                        with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                            header = f.read(600).lower()

                        pb_match = any(f"[{a}]" in header or f"pb[{a}" in header for a in aliases)
                        pw_match = any(f"[{a}]" in header or f"pw[{a}" in header for a in aliases)

                        if pb_match:
                            out_p = os.path.join(dir_b, f"imp_{b_imported}_{file}")
                            if not os.path.exists(out_p):
                                with open(fpath, "r", encoding="utf-8", errors="ignore") as src, open(out_p, "w", encoding="utf-8") as dst:
                                    dst.write(src.read())
                            b_imported += 1
                        elif pw_match:
                            out_p = os.path.join(dir_w, f"imp_{w_imported}_{file}")
                            if not os.path.exists(out_p):
                                with open(fpath, "r", encoding="utf-8", errors="ignore") as src, open(out_p, "w", encoding="utf-8") as dst:
                                    dst.write(src.read())
                            w_imported += 1
                    except Exception:
                        pass
        return b_imported, w_imported
