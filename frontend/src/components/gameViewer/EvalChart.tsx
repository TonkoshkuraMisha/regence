// --- FILE: frontend/src/components/gameViewer/EvalChart.tsx ---
// The evaluation graph of a reviewed game: evaluation in pawns by ply, a click on a point goes to that move. A separate
// chunk (task 36.6): recharts loads only when a graph is shown; the wrapper EvalChart in AnalysisSummary.tsx keeps its
// frame while it loads. Data: ChartPoint list from viewerModel.ts.

import {Area, AreaChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis} from 'recharts';
import type {ChartPoint} from './viewerModel';

/** Evaluation graph by move; a click on a point goes to that move. */
export function EvalChart({data, onSelect}: { data: ChartPoint[]; onSelect: (index: number) => void }) {
    return (
        <div className="h-24 w-full bg-room-dark rounded border border-amber-900/50 p-1">
            <ResponsiveContainer width="100%" height="100%">
                <AreaChart
                    data={data}
                    onClick={(state: { activeTooltipIndex?: unknown } | null) => {
                        if (!state || typeof state.activeTooltipIndex !== 'number') return;
                        onSelect(state.activeTooltipIndex);
                    }}
                >
                    <XAxis dataKey="ply" hide/>
                    <YAxis domain={[-10, 10]} hide/>
                    <ReferenceLine y={0} stroke="#7A4B31" strokeDasharray="3 3"/>
                    <Tooltip
                        contentStyle={{backgroundColor: '#1A120B', borderColor: '#7A4B31', fontSize: '12px', padding: '4px 8px'}}
                        formatter={(_val: unknown, _name: unknown, props: { payload?: ChartPoint }) => [
                            `${props.payload?.display} (${props.payload?.classification})`,
                            props.payload?.label,
                        ]}
                        labelFormatter={() => ''}
                    />
                    <Area type="monotone" dataKey="evalPawns" stroke="#f59e0b" fill="#E6C998" fillOpacity={0.35} strokeWidth={2}/>
                </AreaChart>
            </ResponsiveContainer>
        </div>
    );
}
