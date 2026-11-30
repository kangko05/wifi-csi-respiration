import glob, os, collections
import numpy as np
G = collections.defaultdict(list)
for p in sorted(glob.glob("*.tsv")):
    rec = os.path.basename(p)[:-4]; key = rec[4:8] + rec.rsplit(".", 1)[1][:2]
    for l in open(p):
        c = l.split("\t"); k = "숨" if c[0] == "숨" else "움직임" if c[0] == "움직임" else "멈춤"
        G[(k, key)].append([float(x) for x in c[3:]]); G[(k, "전체")].append([float(x) for x in c[3:]])
N = {0: "되풀이 중앙칸", 2: "되풀이 상위5칸", 3: "되풀이>0.3 칸비율", 5: "자리맞음 상위5칸", 6: "골→마루 시간비율", 7: "오르는 시간비율"}
print("창별 값의 중앙[25,75]. 숨은 인형 주기, 멈춤·움직임은 같은 주기들로 잰 대조")
for k in sorted(G):
    v = np.array(G[k]); print(f"{k[0]:3s} {k[1]:6s} 창 {len(v):4d} | " + " | ".join(f"{n} {np.median(v[:,j]):5.2f}[{np.percentile(v[:,j],25):5.2f},{np.percentile(v[:,j],75):5.2f}]" for j, n in N.items()))
