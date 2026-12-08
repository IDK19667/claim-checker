import assert from 'node:assert/strict';
import { courseGrade, neededOnFinal, gpa, letter } from '../public/grade.js';
const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-6, `${a} != ${b}`);
const cats = [{ name: 'HW', weight: 40 }, { name: 'Tests', weight: 60 }];
// weighted
near(courseGrade(cats, [{cat:'HW',score:8,total:10},{cat:'Tests',score:90,total:100}]), 86);
// empty category: weight redistributed (HW only -> 80)
near(courseGrade(cats, [{cat:'HW',score:8,total:10}]), 80);
// extra credit adds earned, not possible
near(courseGrade(null, [{score:9,total:10},{score:2,total:0,extra:true}]), 110);
// dropped score ignored
near(courseGrade(null, [{score:5,total:10,dropped:true},{score:10,total:10}]), 100);
// ungraded ignored; nothing graded -> null
assert.equal(courseGrade(null, [{score:null,total:10}]), null);
assert.equal(courseGrade(cats, []), null);
// extra-credit-only category has no base and is ignored
near(courseGrade(cats, [{cat:'HW',score:5,total:0,extra:true},{cat:'Tests',score:70,total:100}]), 70);
// final calculator
near(neededOnFinal(80, 20, 90).need, 130 - 0 > 0 ? (90 - 0.8 * 80) / 0.2 : 0);
assert.equal(neededOnFinal(80, 20, 90).ok, false);          // needs 130 -> impossible
near(neededOnFinal(90, 20, 90).need, 90);
assert.equal(neededOnFinal(100, 20, 80).need, 0);           // already secured
assert.equal(neededOnFinal(80, 0, 90).ok, false);           // bad weight
assert.equal(neededOnFinal(80, 100, 90, 110).ok, true);     // extra credit allowed via max
// letters / gpa
assert.equal(letter(92.99), 'A-'); assert.equal(letter(93), 'A'); assert.equal(letter(59.9), 'F');
near(gpa([{pct:95},{pct:85}]), (4 + 3) / 2);
near(gpa([{pct:95,level:'ap'},{pct:85,level:'honors'}]), (5 + 3.5) / 2);
near(gpa([{pct:50,level:'ap'}]), 0);                        // no bonus on an F
assert.equal(gpa([{pct:null}]), null);
console.log('all grade tests passed');
