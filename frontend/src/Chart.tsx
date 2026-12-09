import {
  Bar, BarChart, CartesianGrid, Legend, Line, LineChart,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import type { ChartData } from './chatStream'

// Mid-tone colours that stay legible on both the light and dark themes.
const COLORS = ['#6366f1', '#14b8a6', '#f59e0b', '#ec4899', '#8b5cf6', '#22c55e', '#ef4444', '#64748b']

const formatNumber = (value: unknown) =>
  typeof value === 'number' ? value.toLocaleString(undefined, { maximumFractionDigits: 2 }) : String(value)

const humanize = (key: string) => key.replaceAll('_', ' ')
const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)

export default function Chart({ chart }: { chart: ChartData }) {
  const axes = (
    <>
      <CartesianGrid strokeDasharray="3 4" vertical={false} />
      <XAxis
        dataKey={chart.x_key}
        tickLine={false}
        axisLine={false}
        interval="preserveStartEnd"
        minTickGap={6}
        tick={{ fontSize: 12 }}
        tickMargin={8}
      />
      <YAxis tickLine={false} axisLine={false} tick={{ fontSize: 12 }} tickFormatter={formatNumber} width={56} />
      <Tooltip
        formatter={(value, name) => [formatNumber(value), humanize(String(name))]}
        contentStyle={{ borderRadius: 10 }}
        cursor={{ fillOpacity: 0.08 }}
      />
      {chart.series.length > 1 && <Legend formatter={(value) => humanize(String(value))} />}
    </>
  )

  return (
    <figure className="chart card">
      <figcaption>
        <span className="card-eyebrow">{chart.type === 'line' ? 'Line chart' : 'Bar chart'}</span>
        <span className="chart-title">
          {sentence(`${chart.series.map(humanize).join(', ')} by ${humanize(chart.x_key)}`)}
        </span>
      </figcaption>
      <div className="chart-plot">
        <ResponsiveContainer width="100%" height="100%">
          {chart.type === 'line' ? (
            <LineChart data={chart.data} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
              {axes}
              {chart.series.map((key, index) => (
                <Line
                  key={key}
                  type="monotone"
                  dataKey={key}
                  stroke={COLORS[index % COLORS.length]}
                  strokeWidth={2.5}
                  dot={{ r: 3 }}
                  activeDot={{ r: 5 }}
                />
              ))}
            </LineChart>
          ) : (
            <BarChart data={chart.data} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
              <defs>
                <linearGradient id="bar-gradient-primary" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="#7c7cf7" />
                  <stop offset="100%" stopColor="#a855f7" />
                </linearGradient>
              </defs>
              {axes}
              {chart.series.map((key, index) => (
                <Bar
                  key={key}
                  dataKey={key}
                  fill={index === 0 ? 'url(#bar-gradient-primary)' : COLORS[index % COLORS.length]}
                  radius={[6, 6, 0, 0]}
                  maxBarSize={56}
                />
              ))}
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
      <details className="chart-data">
        <summary>View chart data</summary>
        <div className="result-table">
          <table>
            <thead>
              <tr>{[chart.x_key, ...chart.series].map((key) => <th key={key} scope="col">{key}</th>)}</tr>
            </thead>
            <tbody>
              {chart.data.map((row, index) => (
                <tr key={index}>
                  {[chart.x_key, ...chart.series].map((key) => (
                    <td key={key} className={typeof row[key] === 'number' ? 'is-number' : undefined}>
                      {row[key] === null ? '—' : formatNumber(row[key])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  )
}
