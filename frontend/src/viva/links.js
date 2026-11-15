// Links into the viva simulator (#/viva?course=<id>&topic=<concept>), shared by the
// course page, the dashboard and the exam forecast.
export const vivaLink = (courseId, topicId) => {
    const query = new URLSearchParams(Object.entries({ course: courseId, topic: topicId }).filter(([, v]) => v)).toString();
    return `#/viva${query ? `?${query}` : ''}`;
};
