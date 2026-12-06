import {
  Bar, BarChart, CartesianGrid, Legend, Line, LineChart,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from 'recharts'
import type { ChartData } from './chatStream'

const COLORS = ['#126a65', '#d5772c', '#5851a1', '#b84863', '#3380a8', '#777f31', '#9d622c', '#657682']

export default function Chart({ chart }: { chart: ChartData }) {
  const axes = (
    <>
      <CartesianGrid strokeDasharray="3 3" />
      <XAxis dataKey={chart.x_key} />
      <YAxis />
      <Tooltip />
      <Legend />
    </>
  )

  return (
    <figure className="chart">
      <figcaption>{chart.series.join(', ')} by {chart.x_key}</figcaption>
      <div className="chart-plot">
        <ResponsiveContainer width="100%" height="100%">
          {chart.type === 'line' ? (
            <LineChart data={chart.data}>
              {axes}
              {chart.series.map((key, index) => (
                <Line key={key} type="monotone" dataKey={key} stroke={COLORS[index]} />
              ))}
            </LineChart>
          ) : (
            <BarChart data={chart.data}>
              {axes}
              {chart.series.map((key, index) => (
                <Bar key={key} dataKey={key} fill={COLORS[index]} />
              ))}
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
      <details>
        <summary>View chart data</summary>
        <div className="chart-table">
          <table>
            <thead>
              <tr>{[chart.x_key, ...chart.series].map((key) => <th key={key} scope="col">{key}</th>)}</tr>
            </thead>
            <tbody>
              {chart.data.map((row, index) => (
                <tr key={index}>
                  {[chart.x_key, ...chart.series].map((key) => <td key={key}>{row[key] ?? '—'}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  )
}
