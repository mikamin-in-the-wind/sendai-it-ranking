#!/usr/bin/env python3
"""仙台・宮城IT企業リストの6指標スコア化＋新レート算出。
既存CSVの公開データから機械的に算出し、根拠のない指標は暫定として記録する。
"""
import csv, re, json, argparse, datetime, os

SRC = '/home/hatch/workspace/sendai-it-companies/sendai-it-companies.csv'
EVALUATIONS = '/home/hatch/workspace/sendai-it-companies/evaluations.csv'
CURRENT_YEAR = 2026

def rank_for(avg):
    """総合スコア（6指標の平均）から細分化ランクを返す。"""
    if avg >= 4.5: return 'X'
    if avg >= 4.2: return 'S+'
    if avg >= 4.0: return 'S'
    if avg >= 3.7: return 'S-'
    if avg >= 3.5: return 'A+'
    if avg >= 3.2: return 'A'
    if avg >= 3.0: return 'A-'
    if avg >= 2.7: return 'B+'
    if avg >= 2.5: return 'B'
    if avg >= 2.2: return 'B-'
    if avg >= 2.0: return 'C+'
    if avg >= 1.7: return 'C'
    return 'C-'

def parse_employees(s):
    if not s or s.strip() == '不明':
        return None
    vals = []
    for m in re.finditer(r'(\d[\d,]*)\s*(?:名|人)', s):
        v = int(m.group(1).replace(',', ''))
        if v <= 300000:  # 年号等の誤検出を避ける上限
            vals.append(v)
    return max(vals) if vals else None

def parse_money_oku(s):
    """円表記文字列から億円単位の最大クラスタ値を返す。"""
    if not s or s.strip() == '不明':
        return None
    matches = []
    for m in re.finditer(r'(\d[\d,]*(?:\.\d+)?)\s*(兆|億|万|百万|百万円)', s):
        v = float(m.group(1).replace(',', ''))
        unit = m.group(2)
        if unit == '兆':
            v *= 10000
        elif unit == '万':
            v /= 10000
        elif unit in ('百万', '百万円'):
            v /= 100
        matches.append((m.start(), m.end(), v))
    if not matches:
        # 「300万円」ではなく「3,000,000円」形式など
        m = re.search(r'(\d[\d,]{5,})\s*円', s)
        if m:
            return int(m.group(1).replace(',', '')) / 1e8
        return None
    # 近接する単位を1クラスタとして合算し、最大クラスタを採用
    clusters = [[matches[0]]]
    for prev, cur in zip(matches, matches[1:]):
        if cur[0] - prev[1] <= 4:
            clusters[-1].append(cur)
        else:
            clusters.append([cur])
    return max(sum(v for _, _, v in c) for c in clusters)

def parse_founding_year(s):
    if not s or s.strip() == '不明':
        return None
    m = re.search(r'創業[^0-9]{0,6}(\d{4})', s)
    if m:
        return int(m.group(1))
    m = re.search(r'(\d{4})\s*年', s)
    return int(m.group(1)) if m else None

def score_scale(emp):
    if emp is None: return None
    if emp >= 1000: return 5
    if emp >= 300: return 4
    if emp >= 100: return 3
    if emp >= 30: return 2
    return 1

def score_revenue(oku):
    if oku is None: return None
    if oku >= 1000: return 5
    if oku >= 100: return 4
    if oku >= 10: return 3
    if oku >= 1: return 2
    return 1

def score_capital(oku):
    if oku is None: return None
    if oku >= 100: return 5
    if oku >= 10: return 4
    if oku >= 1: return 3
    if oku >= 0.1: return 2
    return 1

def score_history(year):
    if year is None: return None
    age = CURRENT_YEAR - year
    if age >= 50: return 5
    if age >= 30: return 4
    if age >= 20: return 3
    if age >= 10: return 2
    return 1

# ---- グループ力：主要企業の個別指定（公開情報に基づく） ----
GROUP_OVERRIDE = {}
for n in ['富士通株式会社', '日本電気株式会社（NEC）', 'BIPROGY株式会社', 'アクセンチュア株式会社',
          '株式会社SHIFT', '株式会社サーバーワークス', '株式会社ミロク情報サービス', '株式会社メンバーズ',
          '株式会社両毛システムズ', '株式会社ジーデップ・アドバンス', 'NECネッツエスアイ株式会社']:
    GROUP_OVERRIDE[n] = 5
for n in ['NECソリューションイノベータ株式会社', '株式会社日立ソリューションズ東日本', '株式会社OKIソフトウェア',
          'TIS東北株式会社', '株式会社NTTデータ東北', '三菱総研DCS株式会社', '富士電機ITソリューション株式会社',
          '日鉄ソリューションズ東日本株式会社', 'アビームシステムズ株式会社', 'Astemo仙台株式会社', 'ALH株式会社',
          'エリクソン・ジャパン株式会社', '株式会社BSNアイネット', '株式会社トインクス', '株式会社トークネット']:
    GROUP_OVERRIDE[n] = 4
GROUP_OVERRIDE['七十七デジタルソリューションズ株式会社'] = 3

# ---- 成長性・発信力：個別指定 ----
GROWTH_OVERRIDE = {
    '株式会社SHIFT': 5, '株式会社デジタルゴリラ': 5, 'アイラト株式会社': 5,
    'アクセンチュア株式会社': 5, '富士通株式会社': 4, '日本電気株式会社（NEC）': 4,
    '株式会社サーバーワークス': 4, '株式会社メンバーズ': 4, '株式会社ジーデップ・アドバンス': 4,
    'BIPROGY株式会社': 3, 'NECソリューションイノベータ株式会社': 3,
}

# ---- データ不足項目の個別補完（公開情報ベース、暫定扱い） ----
SCALE_OVERRIDE = {  # (値, 暫定か)
    'エリクソン・ジャパン株式会社': (4, True),       # 日本法人は大規模だが単独従業員数は非公開
    'NECネッツエスアイ株式会社': (5, True),          # 上場・連結約7,800名規模（公開情報）
}
REVENUE_OVERRIDE = {
    'NECネッツエスアイ株式会社': (4, True),          # 連結売上3,000億円超（上場公開情報）
    'エリクソン・ジャパン株式会社': (3, True),
}
HISTORY_OVERRIDE = {
    'NECネッツエスアイ株式会社': (5, True),          # 1953年設立
}
FINANCE_OVERRIDE = {
    '有限会社ST-WORKS': 2,  # 資本金300万円だが決算報告書を自社公開し純資産はプラスで安定
}

def lookup(table, name):
    if name in table:
        return table[name]
    for k, v in table.items():
        if k in name or name.startswith(k):
            return v
    return None

def group_score(name, biz, note, old, emp):
    v = lookup(GROUP_OVERRIDE, name)
    if v is not None:
        return v, False
    text = biz + ' ' + note + ' ' + old
    if 'グループ' in text or '子会社' in text:
        return 3, False
    if emp is not None and emp <= 2:
        return 1, False
    if '合同会社' in name:
        return 1, False
    return 2, False

def growth_score(name, biz, note, emp):
    v = lookup(GROWTH_OVERRIDE, name)
    if v is not None:
        return v, False
    text = biz + ' ' + note
    s = 2
    if re.search(r'AI|ＡＩ', text):
        s += 1
    if any(k in text for k in ['DX', 'SaaS', 'クラウド', 'ローコード', '生成AI']):
        s += 1
    if '大学発' in text or '資金調達' in text:
        s += 1
    if emp is not None and emp <= 2:
        s = 1
    return min(s, 5), False

def main():
    parser = argparse.ArgumentParser(description='仙台・宮城IT企業リストのスコア算定')
    parser.add_argument('--model', default='Muse Spark',
                        help='評価モデル名（evaluations.csvへ記録）')
    parser.add_argument('--reasoning-level', default='high',
                        help='推論レベル（evaluations.csvへ記録）')
    args = parser.parse_args()
    with open(SRC, encoding='utf-8-sig', newline='') as f:
        rows = list(csv.reader(f))
    header, data = rows[0], rows[1:]
    out = []
    provisional_count = 0
    for r in data:
        name, biz = r[0], r[4]
        emp_s, rev_s, found_s, cap_s, old, note = r[5], r[6], r[7], r[8], r[11], r[12]
        prov = []  # 暫定になった指標名

        emp = parse_employees(emp_s)
        rev = parse_money_oku(rev_s)
        cap = parse_money_oku(cap_s)
        year = parse_founding_year(found_s)

        # 1. 規模
        sc = score_scale(emp)
        ov = lookup(SCALE_OVERRIDE, name)
        if ov is not None:
            sc, p = ov
            if p: prov.append('規模')
        elif sc is None:
            # 売上・資本金からのフォールバック（暫定）
            if (rev or 0) >= 100: sc = 4
            elif (rev or 0) >= 10: sc = 3
            elif (cap or 0) >= 1: sc = 3
            elif (cap or 0) >= 0.1: sc = 2
            else: sc = 1
            prov.append('規模')

        # 2. 売上規模
        sr = score_revenue(rev)
        ov = lookup(REVENUE_OVERRIDE, name)
        if ov is not None:
            sr, p = ov
            if p: prov.append('売上規模')
        elif sr is None:
            if emp is not None:
                if emp >= 1000: sr = 4
                elif emp >= 300: sr = 3
                elif emp >= 100: sr = 3
                elif emp >= 30: sr = 2
                else: sr = 1
            else:
                sr = 1
            prov.append('売上規模')

        # 4. 歴史
        sh = score_history(year)
        ov = lookup(HISTORY_OVERRIDE, name)
        if ov is not None:
            sh, p = ov
            if p: prov.append('歴史')
        elif sh is None:
            sh = 2
            prov.append('歴史')

        # 5. グループ力
        sg, _ = group_score(name, biz, note, old, emp)

        # 3. 財務基盤（資本金ベース＋グループ補正）
        sf = score_capital(cap)
        if sf is None:
            if sg == 5: sf = 4
            elif emp is not None and emp >= 300: sf = 3
            elif emp is not None and emp >= 100: sf = 3
            else: sf = 2
            prov.append('財務基盤')
        fv = lookup(FINANCE_OVERRIDE, name)
        if fv is not None:
            sf = fv
        if sg == 5:
            sf = max(sf, 4)
        elif sg == 4:
            sf = max(sf, 3)

        # 6. 成長性・発信力
        sgr, _ = growth_score(name, biz, note, emp)

        scores = [sc, sr, sf, sh, sg, sgr]
        avg = round(sum(scores) / 6, 1)
        rate = rank_for(avg)

        if prov:
            provisional_count += 1
        out.append({
            'name': name, 'scores': scores, 'avg': avg, 'rate': rate,
            'prov': prov, 'emp': emp, 'rev': rev, 'cap': cap, 'year': year,
        })
    # ---- CSVへ列追加して書き出し ----
    REASON = {
        'X': '規模・売上・財務・歴史・グループ力の全指標が最上位クラス',
        'S+': '上場または大手グループ中核で、規模と実績が際立つ',
        'S': '大手グループ所属または地場大手クラスで、規模・歴史・財務の水準が高い',
        'S-': '大手グループ所属または地場大手クラスで、規模・歴史・財務の水準が高い（S圏の下位）',
        'A+': '中堅上位。規模・歴史・財務のバランスが良い（A圏の上位）',
        'A': '中堅上位。規模・歴史・財務のバランスが良い',
        'A-': '中堅上位。規模・歴史・財務のバランスが良い（A圏の下位）',
        'B+': '中小規模。実績はあるが規模・情報開示は限定的（B圏の上位）',
        'B': '中小規模。実績はあるが規模・情報開示は限定的',
        'B-': '中小規模。実績はあるが規模・情報開示は限定的（B圏の下位）',
        'C+': '小規模、または公開データが少なく評価材料が限られる（C圏の上位）',
        'C': '小規模、または公開データが少なく評価材料が限られる',
        'C-': '小規模、または公開データが少なく評価材料が限られる（C圏の下位）',
    }
    by_name = {o['name']: o for o in out}
    SCORE_COLS = ['規模', '売上規模', '財務基盤', '歴史', 'グループ力', '成長性・発信力', '総合スコア', '新レート']
    today = datetime.date.today().isoformat()
    if '評価モデル' not in header:
        header = header + ['評価モデル', '推論レベル', '評価日時']
        data = [list(r) + [args.model, args.reasoning_level, today] for r in data]
    if all(c in header for c in SCORE_COLS):
        # スコア列が既にある場合はその位置を更新する
        idx = {c: header.index(c) for c in SCORE_COLS}
        i_meta = {c: header.index(c) for c in ['評価モデル', '推論レベル', '評価日時']}
        new_rows = [header]
        for r in data:
            o = by_name[r[0]]
            r = list(r)
            if o['prov'] and '【評定注記】' not in r[12]:
                mark = '【評定注記】一部指標（' + '・'.join(o['prov']) + '）はデータ不足のため暫定スコアで算出'
                r[12] = (r[12] + ' ' + mark).strip() if r[12] else mark
            vals = [str(x) for x in o['scores']] + [str(o['avg']), o['rate'] + '：' + REASON[o['rate']]]
            for c, v in zip(SCORE_COLS, vals):
                r[idx[c]] = v
            r[i_meta['評価モデル']] = args.model
            r[i_meta['推論レベル']] = args.reasoning_level
            r[i_meta['評価日時']] = today
            new_rows.append(r)
        new_header = header
    else:
        new_header = header + SCORE_COLS
        new_rows = [new_header]
        for r in data:
            o = by_name[r[0]]
            r = list(r)
            if o['prov']:
                mark = '【評定注記】一部指標（' + '・'.join(o['prov']) + '）はデータ不足のため暫定スコアで算出'
                r[12] = (r[12] + ' ' + mark).strip() if r[12] else mark
            rate_cell = o['rate'] + '：' + REASON[o['rate']]
            new_rows.append(r + [str(x) for x in o['scores']] + [str(o['avg']), rate_cell])
    with open(SRC, 'w', encoding='utf-8-sig', newline='') as f:
        csv.writer(f).writerows(new_rows)
    print('CSV書き出し完了:', len(new_rows) - 1, '社 ×', len(new_header), '列')

    # ---- 評価台帳 evaluations.csv へ今回の評価を追記（モデル別評価の仕組み） ----
    EVAL_HEADER = ['会社名', '評価モデル', '推論レベル', '評価日時', '規模', '売上規模', '財務基盤',
                   '歴史', 'グループ力', '成長性・発信力', '総合スコア', 'ランク', '根拠', '備考']
    eval_exists = os.path.exists(EVALUATIONS)
    with open(EVALUATIONS, 'a', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        if not eval_exists:
            w.writerow(EVAL_HEADER)
        for o in out:
            w.writerow([o['name'], args.model, args.reasoning_level, today]
                       + [str(x) for x in o['scores']]
                       + [str(o['avg']), o['rate'], REASON[o['rate']], 'score.pyによるルールベース算定'])
    print('evaluations.csvへ追記:', len(out), '件（モデル:', args.model, '/ 推論レベル:', args.reasoning_level, ')')

    with open('/tmp/scores.json', 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    import collections
    print('分布:', dict(collections.Counter(o['rate'] for o in out)))
    print('暫定あり:', provisional_count, '/', len(out))
    for o in sorted(out, key=lambda x: -x['avg'])[:20]:
        print(o['avg'], o['rate'], o['name'], o['scores'], '暫定:', o['prov'])
    print('--- bottom ---')
    for o in sorted(out, key=lambda x: x['avg'])[:5]:
        print(o['avg'], o['rate'], o['name'], o['scores'], '暫定:', o['prov'])

if __name__ == '__main__':
    main()
