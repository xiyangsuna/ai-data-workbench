/* Recharts 克制图表（懒加载拆包）：只解释口径——漏斗损耗、平台提及率分母 */
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, Cell, LabelList } from 'recharts'

export function FunnelChart({ funnel, expected }: { funnel: [string, number | null][]; expected: number | null }) {
  return (
    <ResponsiveContainer width="100%" height={168}>
      <BarChart data={funnel.map(([label, v]) => ({ label, value: v ?? 0 }))} layout="vertical" margin={{ left: 8, right: 36, top: 0, bottom: 0 }}>
        <XAxis type="number" hide domain={[0, expected ?? 'dataMax']} />
        <YAxis type="category" dataKey="label" width={64} tickLine={false} axisLine={false} />
        <Tooltip cursor={{ fill: '#f7f7f7' }} formatter={(v: any) => [`${v} 条`, '任务数']} />
        <Bar dataKey="value" radius={[0, 4, 4, 0]} barSize={14} isAnimationActive={false}>
          {funnel.map((_, i) => <Cell key={i} fill={i === funnel.length - 1 ? '#067647' : ['#171717', '#404040', '#737373', '#a3a3a3'][i]} />)}
          <LabelList dataKey="value" position="right" style={{ fontSize: 12, fontWeight: 600, fill: '#171717' }} />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}

export function PlatformChart({ data }: { data: { name: string; rate: number; vd: number | null; mentioned: number | null }[] }) {
  return (
    <ResponsiveContainer width="100%" height={Math.max(120, data.length * 44)}>
      <BarChart layout="vertical" margin={{ left: 8, right: 110, top: 4, bottom: 4 }} data={data}>
        <XAxis type="number" domain={[0, 100]} tickFormatter={(v: number) => `${v}%`} tickLine={false} axisLine={{ stroke: '#e8e8e8' }} />
        <YAxis type="category" dataKey="name" width={92} tickLine={false} axisLine={false} />
        <Tooltip cursor={{ fill: '#f7f7f7' }}
          formatter={(_v: any, _n: any, item: any) => [`${item.payload.rate.toFixed(2)}%${item.payload.mentioned !== null && item.payload.vd !== null ? `（${item.payload.mentioned}/${item.payload.vd}）` : ''}`, '提及率']} />
        <Bar dataKey="rate" fill="#171717" radius={[0, 4, 4, 0]} barSize={16} isAnimationActive={false}>
          <LabelList dataKey="rate" position="right" formatter={(v: any) => `${Number(v).toFixed(2)}%`} style={{ fontSize: 12, fontWeight: 600, fill: '#171717' }} />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  )
}
